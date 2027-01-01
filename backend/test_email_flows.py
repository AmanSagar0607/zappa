import asyncio
import base64
from datetime import datetime,timedelta,timezone
import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from fastapi import FastAPI,Header,HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine,text
from sqlalchemy.pool import StaticPool
from svix.webhooks import Webhook
from email_flow_schema import FLOW_TABLES
import email_flows as flows
import business_settings


class EmailFlowTests(unittest.TestCase):
    def setUp(self):
        self.engine=create_engine('sqlite://',poolclass=StaticPool,connect_args={'check_same_thread':False})
        with self.engine.begin() as db:
            db.execute(text('CREATE TABLE waitlist_signups(email TEXT PRIMARY KEY,consented_at TIMESTAMP)'))
            db.execute(text('CREATE TABLE platform_launch_settings(id TEXT PRIMARY KEY,waitlist_enabled BOOLEAN)'))
            db.execute(text("INSERT INTO platform_launch_settings VALUES ('public',1)"))
            for table in FLOW_TABLES: table.create(db)
            business_settings.business_table.create(db)
            db.execute(business_settings.business_table.insert().values(id='public',**{**business_settings.DEFAULTS,'postal_address':'12 Test Road, Delhi, India 110001'}))
        self.secret='whsec_'+base64.b64encode(b'unit-test-webhook-signing-key-32bytes').decode()
        self.env=patch.dict(os.environ,{'RESEND_API_KEY':'unit-only','RESEND_FROM_EMAIL':'Zappa <hello@zappa.in>',
            'RESEND_DELIVERY_ENABLED':'true','FRONTEND_URL':'https://www.zappa.in','SUPPORT_INBOX_TO':'owner@example.test',
            'EMAIL_POSTAL_ADDRESS':'Public Business Address','RESEND_WEBHOOK_SECRET':self.secret,'RESEND_RECEIVING_API_KEY':'unit-receive'})
        self.env.start()
        self.calls=[]
        async def send(payload,key,idem):
            self.calls.append((payload,idem))
            return 200,json.dumps({'id':'provider-'+str(len(self.calls))})
        self.send=send
        def admin(authorization: str=Header(default='')):
            if not authorization: raise HTTPException(401)
            if authorization!='Bearer owner': raise HTTPException(403)
        self.app=FastAPI()
        self.app.state.waitlist_email_send=send
        flows.install(self.app,self.engine,admin,SimpleNamespace(consume=lambda *args:True))
        self.client=TestClient(self.app)
        self.headers={'authorization':'Bearer owner'}

    def tearDown(self):
        self.client.close()
        self.env.stop()
        self.engine.dispose()

    def member(self,email='first@example.test'):
        with self.engine.begin() as db:
            at=datetime.now(timezone.utc)
            db.execute(text('INSERT INTO waitlist_signups VALUES (:email,:at)'),{'email':email,'at':at})
            flows.ensure_member(db,email,at)
            return dict(db.execute(text('SELECT * FROM waitlist_members WHERE email=:email'),{'email':email}).mappings().one())

    def preview(self,kind='early_access',limit=25):
        return self.client.post('/api/admin/launch/emails/preview',json={'kind':kind,'limit':limit},headers=self.headers)

    def approve(self,campaign):
        return self.client.post('/api/admin/launch/emails/'+campaign['id']+'/send',json={'confirm':True},headers=self.headers)

    def test_non_admin_denied_every_admin_endpoint(self):
        for headers,status in [({},401),({'authorization':'Bearer customer'},403)]:
            self.assertEqual(self.client.get('/api/admin/launch/emails',headers=headers).status_code,status)
            self.assertEqual(self.client.post('/api/admin/launch/emails/preview',json={'kind':'launch'},headers=headers).status_code,status)
            self.assertEqual(self.client.post('/api/admin/launch/emails/00000000-0000-0000-0000-000000000000/send',json={'confirm':True},headers=headers).status_code,status)

    def test_preview_does_not_send_and_approval_is_idempotent(self):
        member=self.member()
        campaign=self.preview().json()
        self.assertEqual(campaign['from'],'Zappa <hello@zappa.in>')
        self.assertEqual(campaign['recipients'],[member['email']])
        self.assertEqual(self.calls,[])
        self.assertEqual(self.client.get('/api/waitlist/invitation?token='+member['manage_token']).status_code,404)
        self.assertEqual(self.approve(campaign).status_code,200)
        self.assertEqual(self.approve(campaign).status_code,200)
        self.assertEqual(len(self.calls),1)
        with self.engine.connect() as db:
            invited=db.execute(text('SELECT * FROM waitlist_members')).mappings().one()
        invitation=self.client.get('/api/waitlist/invitation?token='+invited['invite_token'])
        self.assertEqual(invitation.status_code,200)
        self.assertEqual(invitation.json()['email'],member['email'])
        self.assertEqual(self.preview().status_code,409)

    def test_competing_previews_cannot_duplicate_logical_delivery(self):
        self.member()
        first=self.preview().json()
        second=self.preview().json()
        self.approve(first)
        response=self.approve(second)
        self.assertEqual(response.json()['queued'],0)
        self.assertEqual(len(self.calls),1)

    def test_actual_positions_and_sender(self):
        first=self.member()
        second=self.member('second@example.test')
        campaign=self.preview('position_update').json()
        self.assertEqual(campaign['from'],'Zappa <notifications@zappa.in>')
        self.assertIn('#1',campaign['text'])
        self.assertIn('0 subscribed',campaign['text'])
        self.approve(campaign)
        asyncio.run(flows.process_pending(self.engine,self.send))
        self.assertIn('#2',self.calls[1][0]['text'])
        self.assertIn('1 subscribed',self.calls[1][0]['text'])
        self.assertEqual(first['position'],1)
        self.assertEqual(second['position'],2)
        self.assertEqual(self.preview('position_update').status_code,409)

    def test_unsubscribe_is_explicit_idempotent_and_cancels_queued_updates(self):
        member=self.member()
        campaign=self.preview('position_update').json()
        self.assertEqual(self.client.get('/api/waitlist/unsubscribe?token='+member['manage_token']).status_code,405)
        self.assertEqual(self.client.post('/api/waitlist/unsubscribe?token='+member['manage_token']).status_code,200)
        self.assertEqual(self.client.post('/api/waitlist/unsubscribe?token='+member['manage_token']).status_code,200)
        self.approve(campaign)
        asyncio.run(flows.process_pending(self.engine,self.send))
        self.assertEqual(self.calls,[])
        self.assertEqual(self.preview().status_code,409)
        self.assertEqual(self.client.post('/api/waitlist/unsubscribe?token='+'f'*64).status_code,404)

    def test_all_campaign_sends_block_without_address_and_pending_jobs_stay_queued(self):
        self.member()
        campaigns=[self.preview(kind).json() for kind in ('early_access','position_update','launch')]
        with self.engine.begin() as db: db.execute(text("UPDATE platform_business_settings SET postal_address=''"))
        for campaign in campaigns: self.assertEqual(self.approve(campaign).status_code,409)
        self.assertEqual(self.calls,[])
        self.assertFalse(self.client.get('/api/admin/launch/emails',headers=self.headers).json()['postal_address_configured'])

    def test_dispatch_rechecks_address_after_campaign_is_approved(self):
        self.member()
        campaign=self.preview().json()
        async def temporary(*args): return 500,'error'
        self.app.state.waitlist_email_send=temporary
        self.assertEqual(self.approve(campaign).status_code,200)
        with self.engine.begin() as db:
            db.execute(text("UPDATE platform_business_settings SET postal_address=''"))
            db.execute(text("UPDATE email_flow_outbox SET next_attempt_at=:at WHERE status='pending'"),{'at':datetime.now(timezone.utc)-timedelta(minutes=1)})
        asyncio.run(flows.process_pending(self.engine,self.send))
        self.assertEqual(self.calls,[])

    def test_launch_requires_public_access_and_postal_address(self):
        self.member()
        campaign=self.preview('launch').json()
        self.assertEqual(self.approve(campaign).status_code,409)
        with self.engine.begin() as db:
            db.execute(text('UPDATE platform_launch_settings SET waitlist_enabled=0'))
        with self.engine.begin() as db: db.execute(text("UPDATE platform_business_settings SET postal_address=''"))
        self.assertEqual(self.approve(campaign).status_code,409)
        with self.engine.begin() as db: db.execute(text("UPDATE platform_business_settings SET postal_address='12 Test Road, Delhi, India 110001'"))
        self.assertEqual(self.approve(campaign).status_code,200)
        payload=self.calls[0][0]
        self.assertIn('12 Test Road, Delhi, India 110001',payload['text'])
        self.assertEqual(payload['reply_to'],'support@zappa.in')
        self.assertIn('List-Unsubscribe-Post',payload['headers'])

    def test_preview_expires_and_confirmation_is_required(self):
        self.member()
        campaign=self.preview().json()
        response=self.client.post('/api/admin/launch/emails/'+campaign['id']+'/send',json={'confirm':False},headers=self.headers)
        self.assertEqual(response.status_code,422)
        with self.engine.begin() as db:
            db.execute(text('UPDATE email_campaigns SET expires_at=:at'),{'at':datetime.now(timezone.utc)-timedelta(seconds=1)})
        self.assertEqual(self.approve(campaign).status_code,409)

    def test_support_forwards_to_fixed_owner_with_customer_reply_to(self):
        response=self.client.post('/api/support',json={'email':'customer@example.test','subject':'A question','message':'Please help','consent':True})
        self.assertEqual(response.status_code,202)
        payload=self.calls[0][0]
        self.assertEqual(payload['from'],'Zappa Support <support@zappa.in>')
        self.assertEqual(payload['to'],['owner@example.test'])
        self.assertEqual(payload['reply_to'],'customer@example.test')
        self.assertEqual(self.client.post('/api/support',json={'email':'customer@example.test','subject':'A question','message':'Please help','consent':False}).status_code,422)
        count=len(self.calls)
        self.assertEqual(self.client.post('/api/support',json={'email':'customer@example.test','subject':'Bot','message':'Bot','consent':True,'website':'spam'}).status_code,202)
        self.assertEqual(len(self.calls),count)

    def signed_webhook(self,payload,event_id='msg_test001'):
        body=json.dumps(payload)
        at=datetime.now(timezone.utc)
        headers={'svix-id':event_id,'svix-timestamp':str(int(at.timestamp())),
                 'svix-signature':Webhook(self.secret).sign(event_id,at,body),'content-type':'application/json'}
        return self.client.post('/api/email/webhook',content=body,headers=headers)

    def test_provider_webhooks_require_signature_and_deduplicate_receipts(self):
        event={'type':'email.delivered','data':{'email_id':'00000000-0000-0000-0000-000000000001'}}
        self.assertEqual(self.client.post('/api/email/webhook',json=event).status_code,400)
        self.assertEqual(self.signed_webhook(event).status_code,200)
        self.assertEqual(self.signed_webhook(event).status_code,200)
        with self.engine.connect() as db:
            self.assertEqual(db.execute(text('SELECT COUNT(*) FROM email_webhook_receipts')).scalar_one(),1)
        self.assertEqual(self.calls,[])

    def test_bounce_suppresses_future_updates(self):
        member=self.member()
        self.approve(self.preview().json())
        event={'type':'email.complained','data':{'email_id':'provider-1'}}
        self.assertEqual(self.signed_webhook(event).status_code,200)
        self.assertEqual(self.preview('position_update').status_code,409)


if __name__=='__main__': unittest.main()
