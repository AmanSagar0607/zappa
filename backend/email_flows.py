"""Explicitly approved email campaigns, unsubscribe and support delivery."""
import business_settings
import asyncio
import html
import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from email.utils import parseaddr
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import text
from svix.webhooks import Webhook, WebhookVerificationError
from waitlist_email import configuration, resend_request, utc

SENDERS = {'early_access': 'Zappa <hello@zappa.in>', 'launch': 'Zappa <hello@zappa.in>',
           'position_update': 'Zappa <notifications@zappa.in>', 'support': 'Zappa Support <support@zappa.in>'}
SUBJECTS = {'early_access': 'Your Zappa early access invitation', 'launch': 'Zappa is open — take a clearer look',
            'position_update': 'Your Zappa waitlist update'}
log = logging.getLogger('zappa.email_flows')


def now(): return datetime.now(timezone.utc)
def token(): return uuid4().hex + uuid4().hex
def origin(): return os.getenv('FRONTEND_URL', 'https://www.zappa.in').rstrip('/')


def email_address(value):
    value = value.strip().lower()
    if not re.fullmatch(r'[^@\s]{1,64}@[^@\s]{1,189}\.[^@\s]{2,63}', value):
        raise HTTPException(422, 'Enter a valid email address')
    return value


def ensure_member(db, email, at):
    row=db.execute(text('''INSERT INTO waitlist_members(email,manage_token,created_at)
        VALUES (:email,:token,:at) ON CONFLICT(email) DO NOTHING RETURNING manage_token,position'''), {'email': email, 'token': token(), 'at': at}).mappings().first()
    return row or db.execute(text('SELECT manage_token,position FROM waitlist_members WHERE email=:email'),{'email':email}).mappings().one()


def render(kind, member, business=None):
    position = int(member['position'])
    ahead = int(member.get('ahead', 0))
    url = origin()
    if kind == 'early_access':
        title, body, link, cta = ('Your invitation is here.',
            'You’re invited to try Zappa’s cookie-free analytics. Create your account to connect your website and start exploring.',
            url + '/early-access?token=' + member['invite_token'], 'Get early access')
    elif kind == 'launch':
        title, body, link, cta = ('Zappa is open.',
            'Thanks for being part of the waitlist. Zappa is now open: a clearer way to understand your website while respecting visitors’ privacy.',
            url + '/sign-up', 'Open Zappa')
    else:
        title, body, link, cta = ('Your place on the list.',
            f'Your recorded signup number is #{position:,}. At the time of this update, {ahead:,} subscribed, not-yet-invited people are ahead of you. This is not a promised access date or priority guarantee.',
            url + '/waitlist', 'Visit Zappa')
    unsubscribe = url + '/waitlist/preferences?token=' + member['manage_token']
    one_click = url + '/api/waitlist/unsubscribe?token=' + member['manage_token']
    business=business or dict(business_settings.DEFAULTS)
    address=business['postal_address']
    footer_html,footer_text=business_settings.footer(business,unsubscribe)
    plain = f'{title}\n\n{body}\n\n{cta}: {link}\n\n{footer_text}\nSupport: {business['support_email']}'
    markup = f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{html.escape(SUBJECTS[kind])}</title></head>
    <body style="margin:0;background:#f5f4f0;color:#24231f;font-family:Arial,sans-serif"><table role="presentation" width="100%"><tr><td style="padding:32px 20px">
    <table role="presentation" width="100%" style="max-width:560px;margin:auto;background:white;border-radius:16px"><tr><td style="padding:32px">
    <p style="font-size:22px;font-weight:bold;color:#b84c32">zappa</p><h1 style="font-size:30px;line-height:1.2">{html.escape(title)}</h1>
    <p style="font-size:16px;line-height:1.7">{html.escape(body)}</p><p style="margin:28px 0"><a href="{html.escape(link,quote=True)}" style="color:#a3422d">{cta} →</a></p>
    {footer_html}
    </td></tr></table></td></tr></table></body></html>'''
    return {'from': SENDERS[kind], 'to': [member['email']], 'subject': SUBJECTS[kind], 'text': plain,
            'html': markup, 'reply_to': business['support_email'], 'headers': {'List-Unsubscribe': '<' + one_click + '>',
            'List-Unsubscribe-Post': 'List-Unsubscribe=One-Click'}}


def queue(db, *, email, kind, event_key, payload, at, member_email=None, campaign_id=None, status='pending'):
    return db.execute(text('''INSERT INTO email_flow_outbox
        (id,email,member_email,campaign_id,kind,event_key,payload,status,attempts,created_at,next_attempt_at)
        VALUES (:id,:email,:member,:campaign,:kind,:event,:payload,:status,0,:at,:at)
        ON CONFLICT(email,event_key) DO NOTHING RETURNING id'''),
        {'id': str(uuid4()), 'email': email, 'member': member_email, 'campaign': campaign_id, 'kind': kind,
         'event': event_key, 'payload': json.dumps(payload), 'status': status, 'at': at}).scalar_one_or_none()


async def process_pending(engine, send=None, *, limit=10):
    config = configuration()
    if not config: return 0
    send = send or resend_request
    at = now()
    with engine.begin() as db:
        ids = db.execute(text("""SELECT id FROM email_flow_outbox WHERE status IN ('pending','sending')
            AND next_attempt_at<=:at ORDER BY created_at LIMIT :limit"""), {'at': at, 'limit': min(max(limit,1),20)}).scalars().all()
    accepted = 0
    for job_id in ids:
        with engine.begin() as db:
            current=db.execute(text('SELECT kind,payload FROM email_flow_outbox WHERE id=:id'),{'id':job_id}).mappings().first()
            business=business_settings.read(db)
            if current and current['kind']!='support':
                address=business['postal_address']
                if not business_settings.valid_address(address): continue
                footer_text=business_settings.footer(business)[1].split('\n\n')[0]
                if footer_text not in json.loads(current['payload']).get('text',''):
                    db.execute(text("UPDATE email_flow_outbox SET status='cancelled',last_error='business_details_changed' WHERE id=:id AND status IN ('pending','sending')"),{'id':job_id})
                    continue
            row = db.execute(text("""UPDATE email_flow_outbox SET status='sending',attempts=attempts+1,
                first_attempt_at=COALESCE(first_attempt_at,:at),next_attempt_at=:lease
                WHERE id=:id AND status IN ('pending','sending') AND next_attempt_at<=:at
                RETURNING *"""), {'id': job_id, 'at': at, 'lease': at+timedelta(minutes=5)}).mappings().first()
            if not row: continue
            member = db.execute(text('SELECT unsubscribed_at FROM waitlist_members WHERE email=:email'),
                {'email': row['member_email']}).mappings().first() if row['member_email'] else None
        status, error, message_id = 'failed', 'retry_window_expired', None
        if member and member['unsubscribed_at'] is not None:
            status, error = 'cancelled', 'unsubscribed'
        elif row['attempts'] <= 5 and at-utc(row['first_attempt_at']) < timedelta(hours=23):
            try:
                payload = json.loads(row['payload'])
                code, body = await asyncio.wait_for(send(payload, config[0], 'zappa-email/' + row['id']), timeout=6)
                data = json.loads(body) if 200 <= code < 300 else {}
                if 200 <= code < 300 and isinstance(data,dict) and isinstance(data.get('id'),str) and data['id']:
                    status, error, message_id = 'sent', None, data['id']
                    accepted += 1
                elif code==429 or code>=500: status,error = 'pending','provider_temporary'
                else: error = 'provider_rejected'
            except Exception:
                status,error = 'pending','transport_temporary'
        if row['attempts']>=5 and status=='pending': status='failed'
        with engine.begin() as db:
            db.execute(text("""UPDATE email_flow_outbox SET status=:status,last_error=:error,resend_message_id=:message,
                sent_at=:sent,next_attempt_at=:next WHERE id=:id AND status='sending' AND attempts=:attempts"""),
                {'id':job_id,'attempts':row['attempts'],'status':status,'error':error,'message':message_id,
                 'sent':at if status=='sent' else None,'next':at+timedelta(minutes=2**row['attempts'])})
            if status=='sent' and row['kind']=='early_access':
                db.execute(text('UPDATE waitlist_members SET invited_at=COALESCE(invited_at,:at) WHERE email=:email'), {'at':at,'email':row['member_email']})
        if error: log.warning('Email flow %s: %s',status,error)
        if status=='pending': break  # Do not hold Worker ingestion behind an unavailable provider.
        if accepted and len(ids)>1: await asyncio.sleep(.6)  # Respect provider sending rate.
    return accepted


class PreviewInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['early_access','launch','position_update']
    limit: int = Field(default=25, ge=1, le=100, strict=True)


class SendInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    confirm: StrictBool


class SupportInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    email: str = Field(min_length=3,max_length=254)
    subject: str = Field(min_length=1,max_length=120)
    message: str = Field(min_length=1,max_length=4000)
    consent: StrictBool
    website: str = Field(default='',max_length=200)


def install(app, engine, require_admin, limiter):
    router = APIRouter(prefix='/api/admin/launch/emails',dependencies=[Depends(require_admin)])

    @router.get('')
    async def settings(response: Response):
        response.headers['Cache-Control']='private, no-store'
        with engine.connect() as db:
            counts=db.execute(text('''SELECT COUNT(*) AS total,
                SUM(CASE WHEN unsubscribed_at IS NULL THEN 1 ELSE 0 END) AS subscribed,
                SUM(CASE WHEN invited_at IS NOT NULL THEN 1 ELSE 0 END) AS invited FROM waitlist_members''')).mappings().one()
            campaigns=db.execute(text('''SELECT c.*,COALESCE(SUM(CASE WHEN o.status='sent' THEN 1 ELSE 0 END),0) AS sent,
                COALESCE(SUM(CASE WHEN o.status='failed' THEN 1 ELSE 0 END),0) AS failed FROM email_campaigns c
                LEFT JOIN email_flow_outbox o ON o.campaign_id=c.id GROUP BY c.id,c.kind,c.status,c.recipient_count,c.created_at,c.expires_at
                ORDER BY c.created_at DESC LIMIT 20''')).mappings().all()
            business=business_settings.read(db)
            enabled=db.execute(text("SELECT waitlist_enabled FROM platform_launch_settings WHERE id='public'")).scalar_one()
        return {'configured':bool(configuration()),'senders':SENDERS,'support_inbox_configured':bool(os.getenv('SUPPORT_INBOX_TO')),
                'postal_address_configured':business_settings.valid_address(business['postal_address']),'waitlist_enabled':bool(enabled),
                'counts':{k:int(v or 0) for k,v in counts.items()},'campaigns':[dict(c) for c in campaigns]}

    @router.post('/preview')
    async def preview(data: PreviewInput, response: Response):
        response.headers['Cache-Control']='private, no-store'
        at, campaign_id = now(), str(uuid4())
        event_key = {'early_access':'early-access/v1','launch':'launch/v1','position_update':'position/'+at.date().isoformat()}[data.kind]
        with engine.begin() as db:
            rows=db.execute(text('''SELECT m.*,
                (SELECT COUNT(*) FROM waitlist_members p WHERE p.position<m.position AND p.invited_at IS NULL AND p.unsubscribed_at IS NULL) AS ahead
                FROM waitlist_members m WHERE m.unsubscribed_at IS NULL
                AND (:all_members=1 OR m.invited_at IS NULL)
                AND NOT EXISTS (SELECT 1 FROM email_flow_outbox o WHERE o.email=m.email AND o.event_key=:event AND o.status IN ('pending','sending','sent'))
                ORDER BY m.position LIMIT :limit'''), {'all_members':int(data.kind=='launch'),'event':event_key,'limit':data.limit}).mappings().all()
            if not rows: raise HTTPException(409,'No eligible recipients for this email flow')
            db.execute(text("INSERT INTO email_campaigns(id,kind,status,recipient_count,created_at,expires_at) VALUES (:id,:kind,'draft',:count,:at,:expiry)"),
                {'id':campaign_id,'kind':data.kind,'count':len(rows),'at':at,'expiry':at+timedelta(minutes=15)})
            example=None
            for member in rows:
                member=dict(member)
                if not member['invite_token']:
                    # Do not rotate a previously previewed token; another draft may refer to it.
                    proposed=token()
                    db.execute(text('UPDATE waitlist_members SET invite_token=:token WHERE email=:email AND invite_token IS NULL'), {'token':proposed,'email':member['email']})
                    member['invite_token']=db.execute(text('SELECT invite_token FROM waitlist_members WHERE email=:email'),{'email':member['email']}).scalar_one()
                payload=render(data.kind,member,business_settings.read(db))
                if example is None: example=payload
                # Draft jobs belong only to their own campaign. The global event key
                # is reserved atomically when that campaign is explicitly approved.
                queue(db,email=member['email'],member_email=member['email'],kind=data.kind,event_key='draft/'+campaign_id,
                    payload=payload,at=at,campaign_id=campaign_id,status='draft')
        return {'id':campaign_id,'kind':data.kind,'recipient_count':len(rows),'from':example['from'],'subject':example['subject'],
                'text':example['text'],'recipients':[r['email'] for r in rows],'expires_at':at+timedelta(minutes=15)}

    @router.post('/{campaign_id}/send')
    async def approve(campaign_id: str, data: SendInput, response: Response):
        response.headers['Cache-Control']='private, no-store'
        try: campaign_id=str(UUID(campaign_id))
        except ValueError: raise HTTPException(404,'Campaign not found')
        if not data.confirm: raise HTTPException(422,'Explicit confirmation is required')
        if not configuration(): raise HTTPException(503,'Resend sending is not configured')
        at=now()
        with engine.begin() as db:
            # Locking the campaign row makes repeated send clicks idempotent.
            suffix=' FOR UPDATE' if engine.dialect.name=='postgresql' else ''
            campaign=db.execute(text('SELECT * FROM email_campaigns WHERE id=:id'+suffix),{'id':campaign_id}).mappings().first()
            if not campaign: raise HTTPException(404,'Campaign not found')
            if campaign['status']!='draft': return {'id':campaign_id,'queued':campaign['recipient_count'],'status':campaign['status']}
            if utc(campaign['expires_at'])<at: raise HTTPException(409,'Preview expired; create a fresh preview')
            business=business_settings.read(db)
            address=business['postal_address']
            if not business_settings.valid_address(address): raise HTTPException(409,'Configure a valid public mailing address in Business details before sending campaigns')
            if campaign['kind']=='launch':
                if db.execute(text("SELECT waitlist_enabled FROM platform_launch_settings WHERE id='public'")).scalar_one():
                    raise HTTPException(409,'Open public access before announcing the launch')
            event_key={'early_access':'early-access/v1','launch':'launch/v1','position_update':'position/'+utc(campaign['created_at']).date().isoformat()}[campaign['kind']]
            draft=db.execute(text("SELECT * FROM email_flow_outbox WHERE campaign_id=:id AND status='draft'"),{'id':campaign_id}).mappings().all()
            footer_text=business_settings.footer(business)[1].split('\n\n')[0]
            if any(footer_text not in json.loads(r['payload'])['text'] for r in draft):
                raise HTTPException(409,'Public business details changed; create a fresh preview')
            queued=0
            for row in draft:
                # Insert the unique logical delivery; competing previews cannot both send.
                created=queue(db,email=row['email'],member_email=row['member_email'],kind=row['kind'],event_key=event_key,
                    payload=json.loads(row['payload']),at=at,campaign_id=campaign_id)
                queued+=int(created is not None)
            db.execute(text("UPDATE email_flow_outbox SET status='cancelled' WHERE campaign_id=:id AND status='draft'"),{'id':campaign_id})
            db.execute(text("UPDATE email_campaigns SET status='queued',recipient_count=:count WHERE id=:id"),{'id':campaign_id,'count':queued})
        await process_pending(engine,getattr(app.state,'waitlist_email_send',None),limit=1)
        return {'id':campaign_id,'queued':queued,'status':'queued'}

    app.include_router(router)

    @app.post('/api/waitlist/unsubscribe')
    async def unsubscribe(response: Response, token: str=Query(min_length=64,max_length=64,pattern='^[a-f0-9]{64}$')):
        response.headers['Cache-Control']='no-store'
        with engine.begin() as db:
            email=db.execute(text('UPDATE waitlist_members SET unsubscribed_at=COALESCE(unsubscribed_at,:at) WHERE manage_token=:token RETURNING email'),{'at':now(),'token':token}).scalar_one_or_none()
            if not email: raise HTTPException(404,'This email preference link is invalid')
            db.execute(text("UPDATE email_flow_outbox SET status='cancelled',last_error='unsubscribed' WHERE member_email=:email AND status IN ('draft','pending')"),{'email':email})
        return {'unsubscribed':True}

    @app.get('/api/waitlist/invitation')
    async def invitation(response: Response, token: str=Query(min_length=64,max_length=64,pattern='^[a-f0-9]{64}$')):
        response.headers['Cache-Control']='private, no-store'
        with engine.connect() as db:
            member=db.execute(text('SELECT email,invited_at FROM waitlist_members WHERE invite_token=:token'),{'token':token}).mappings().first()
        if not member or not member['invited_at'] or now()-utc(member['invited_at'])>timedelta(days=30):
            raise HTTPException(404,'This invitation is invalid or expired')
        return {'valid':True,'email':member['email']}

    @app.post('/api/support',status_code=202)
    async def support(data: SupportInput):
        if data.website: return {'accepted':True}
        email=email_address(data.email)
        if not data.consent: raise HTTPException(422,'Please agree to being contacted about your enquiry')
        if not data.subject.strip() or not data.message.strip(): raise HTTPException(422,'Enter a subject and message')
        if '\r' in data.subject or '\n' in data.subject: raise HTTPException(422,'Use a single-line subject')
        if not limiter.consume('support-global',30,60) or not limiter.consume('support:'+email,3,3600): raise HTTPException(429,'Please wait before sending another enquiry')
        target=os.getenv('SUPPORT_INBOX_TO','').strip()
        if not target: raise HTTPException(503,'Support is temporarily unavailable')
        target=email_address(target)
        ticket_id,at=str(uuid4()),now()
        with engine.begin() as db:
            db.execute(text('INSERT INTO support_enquiries(id,email,subject,message,created_at) VALUES (:id,:email,:subject,:message,:at)'),
                {'id':ticket_id,'email':email,'subject':data.subject.strip(),'message':data.message.strip(),'at':at})
            queue(db,email=target,kind='support',event_key='support/'+ticket_id,at=at,
                payload={'from':SENDERS['support'],'to':[target],'reply_to':email,'subject':'[Zappa support] '+data.subject.strip(),
                         'text':f"From: {email}\n\n{data.message.strip()}\n\nTicket: {ticket_id}"})
        await process_pending(engine,getattr(app.state,'waitlist_email_send',None),limit=1)
        return {'accepted':True}

    @app.post('/api/email/webhook')
    async def webhook(request: Request):
        secret=os.getenv('RESEND_WEBHOOK_SECRET','')
        if not secret: raise HTTPException(503,'Email webhook is not configured')
        chunks,size=[],0
        async for chunk in request.stream():
            size+=len(chunk)
            if size>262144: raise HTTPException(413,'Webhook too large')
            chunks.append(chunk)
        try:
            event=Webhook(secret).verify(b''.join(chunks),{h:request.headers.get(h,'') for h in ('svix-id','svix-timestamp','svix-signature')})
        except (WebhookVerificationError,ValueError): raise HTTPException(400,'Invalid webhook signature')
        event_id=request.headers.get('svix-id','')
        kind=event.get('type','')
        data=event.get('data',{})
        if not isinstance(data,dict): raise HTTPException(400,'Invalid webhook data')
        with engine.begin() as db:
            inserted=db.execute(text('INSERT INTO email_webhook_receipts(id,kind,created_at) VALUES (:id,:kind,:at) ON CONFLICT(id) DO NOTHING RETURNING id'),{'id':event_id,'kind':kind,'at':now()}).scalar_one_or_none()
            if not inserted: return {'received':True}
            if kind in ('email.bounced','email.complained','email.suppressed'):
                # Only suppress the member tied to an application outbox message.
                row=db.execute(text('SELECT member_email FROM email_flow_outbox WHERE resend_message_id=:id'),{'id':data.get('email_id','')}).mappings().first()
                if row and row['member_email']:
                    db.execute(text('UPDATE waitlist_members SET unsubscribed_at=COALESCE(unsubscribed_at,:at) WHERE email=:email'),{'at':now(),'email':row['member_email']})
        return {'received':True}
