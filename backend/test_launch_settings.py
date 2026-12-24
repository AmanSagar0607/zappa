import unittest
from fastapi import FastAPI, Header, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool
import launch_settings


class LaunchSettingsTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite://', poolclass=StaticPool, connect_args={'check_same_thread': False})
        with self.engine.begin() as db:
            db.execute(text('CREATE TABLE platform_launch_settings(id TEXT PRIMARY KEY,waitlist_enabled BOOLEAN NOT NULL,updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)'))
            db.execute(text("INSERT INTO platform_launch_settings(id,waitlist_enabled) VALUES ('public',1)"))
            db.execute(text('CREATE TABLE waitlist_signups(email TEXT PRIMARY KEY,consented_at TIMESTAMP)'))
            db.execute(text("INSERT INTO waitlist_signups VALUES ('waiting@example.test',CURRENT_TIMESTAMP)"))
        def admin(authorization: str = Header(default='')):
            if not authorization: raise HTTPException(401)
            if authorization != 'Bearer admin': raise HTTPException(403)
        app = FastAPI()
        launch_settings.install(app, self.engine, admin)
        self.client = TestClient(app)

    def tearDown(self):
        self.client.close()
        self.engine.dispose()

    def test_non_admin_denied_every_admin_route_including_changes(self):
        for headers, status in [({}, 401), ({'authorization':'Bearer customer'}, 403)]:
            for path in ['/api/admin/launch/settings', '/api/admin/launch/waitlist']:
                self.assertEqual(self.client.get(path, headers=headers).status_code, status)
            self.assertEqual(self.client.patch('/api/admin/launch/settings', json={'waitlist_enabled': False}, headers=headers).status_code, status)
        self.assertEqual(self.client.get('/api/launch-mode').json(), {'waitlist_enabled': True})

    def test_switch_persists_and_public_endpoint_never_returns_emails(self):
        headers = {'authorization':'Bearer admin'}
        for enabled in [False, True]:
            self.assertEqual(self.client.patch('/api/admin/launch/settings', json={'waitlist_enabled': enabled}, headers=headers).status_code, 200)
            public = self.client.get('/api/launch-mode')
            self.assertEqual(public.json(), {'waitlist_enabled': enabled})
            self.assertIn('no-store', public.headers['cache-control'])
        private = self.client.get('/api/admin/launch/waitlist', headers=headers)
        self.assertEqual(private.json()['rows'][0]['email'], 'waiting@example.test')
        self.assertIn('no-store', private.headers['cache-control'])
        self.assertEqual(self.client.get('/api/admin/launch/waitlist?page_size=101', headers=headers).status_code, 422)
        self.assertEqual(self.client.patch('/api/admin/launch/settings', json={'waitlist_enabled':'false'}, headers=headers).status_code, 422)


if __name__ == '__main__': unittest.main()
