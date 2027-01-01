import unittest
from fastapi import FastAPI,Header,HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
import business_settings as business

class BusinessTests(unittest.TestCase):
    def setUp(self):
        self.engine=create_engine('sqlite://',poolclass=StaticPool,connect_args={'check_same_thread':False})
        business.business_table.create(self.engine)
        def admin(authorization:str=Header(default='')):
            if not authorization: raise HTTPException(401)
            if authorization!='Bearer owner': raise HTTPException(403)
        app=FastAPI();business.install(app,self.engine,admin);self.client=TestClient(app)
        self.headers={'authorization':'Bearer owner'}
    def tearDown(self):
        self.client.close();self.engine.dispose()
    def test_admin_only_and_public_safe_defaults(self):
        for headers,status in [({},401),({'authorization':'Bearer customer'},403)]:
            self.assertEqual(self.client.get('/api/admin/launch/business',headers=headers).status_code,status)
            self.assertEqual(self.client.patch('/api/admin/launch/business',headers=headers,json=business.DEFAULTS).status_code,status)
        self.assertEqual(self.client.get('/api/business-info').json(),business.DEFAULTS)
    def test_updates_are_central_and_address_can_remain_unpublished(self):
        data={**business.DEFAULTS,'legal_operator':'Aman Sagar'}
        self.assertEqual(self.client.patch('/api/admin/launch/business',headers=self.headers,json=data).status_code,200)
        self.assertEqual(self.client.get('/api/business-info').json(),data)
        for address in ['Pending','[Valid business mailing address], India','example address to be added later','']:
            result=self.client.patch('/api/admin/launch/business',headers=self.headers,json={**data,'postal_address':address})
            self.assertEqual(result.status_code,200 if not address else 422)
        self.assertEqual(self.client.patch('/api/admin/launch/business',headers=self.headers,json={**data,'support_email':'bad\r\nBcc: x@y.in'}).status_code,422)
        self.assertEqual(self.client.patch('/api/admin/launch/business',headers=self.headers,json={**data,'private_inbox':'secret'}).status_code,422)
    def test_footer_escapes_identity_and_omits_missing_address(self):
        markup,plain=business.footer({**business.DEFAULTS,'legal_operator':'Aman <Sagar>'},'https://www.zappa.in/waitlist/preferences?token=test')
        self.assertIn('Aman &lt;Sagar&gt;',markup)
        self.assertIn('https://www.zappa.in/privacy',plain)
        self.assertIn('Unsubscribe',markup)
        self.assertNotIn('Pending',plain)
        self.assertNotIn('[Valid',plain)
