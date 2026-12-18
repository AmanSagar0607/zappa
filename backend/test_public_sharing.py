import importlib.util
import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from public_sharing import PublicSharing, issue, verify


class Limiter:
    allowed = True
    def consume(self, *args): return self.allowed


class PublicSharingTests(unittest.TestCase):
    secret = 'test-only-public-sharing-secret-at-least-32-characters'

    def setUp(self):
        # Isolated unit storage only; never uses the application's DATABASE_URL.
        self.engine = create_engine('sqlite://', poolclass=StaticPool, connect_args={'check_same_thread': False})
        with self.engine.begin() as db:
            for statement in [
                'CREATE TABLE projects (id TEXT PRIMARY KEY,user_id TEXT)',
                "INSERT INTO projects VALUES ('p','owner'),('other-project','other')",
                'CREATE TABLE clerk_profiles (clerk_id TEXT PRIMARY KEY,deleted_at TIMESTAMP)',
                "INSERT INTO clerk_profiles VALUES ('owner',NULL),('other',NULL)",
                'CREATE TABLE events (project_id TEXT,visitor_id TEXT,name TEXT,occurred_at TEXT)',
            ]: db.execute(text(statement))
            spec = importlib.util.spec_from_file_location('sharing_migration', Path(__file__).parent / 'migrations/versions/0015_public_sharing.py')
            migration = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(migration)
            with Operations.context(MigrationContext.configure(db)): migration.upgrade()
            for project, visitor, name, age in [('p', 'v1', 'pageview', 0), ('p', 'v1', 'pageview', 0), ('p', 'v2', 'click', 0), ('p', 'old', 'pageview', 8), ('other-project', 'secret', 'pageview', 0)]:
                db.execute(text('INSERT INTO events VALUES (:p,:v,:n,:at)'), {'p': project, 'v': visitor, 'n': name, 'at': (datetime.now(timezone.utc) - timedelta(days=age, seconds=1)).isoformat()})
        self.limiter = Limiter()
        self.service = PublicSharing(self.engine, self.limiter, lambda: self.secret)
        app = FastAPI()
        async def session(request: Request): return {'id': request.headers.get('x-test-owner', 'owner')}
        def owned(db, project, user):
            if not db.execute(text('SELECT id FROM projects WHERE id=:id AND user_id=:user'), {'id': project, 'user': user}).first():
                raise HTTPException(404, 'Project not found')
        self.service.install(app, session, owned)
        self.client = TestClient(app)

    def tearDown(self): self.engine.dispose()

    def save(self, enabled=True, permissions=None, **kwargs):
        return self.client.patch('/api/projects/p/public-sharing', json={'enabled': enabled, 'permissions': permissions if permissions is not None else ['visitors', 'pageviews', 'history', 'comparison', 'realtime']}, **kwargs)

    def public(self, token, **params):
        return self.client.get('/api/public/insights', params={'token': token, **params})

    def test_default_is_private_and_only_owner_can_manage(self):
        default = self.client.get('/api/projects/p/public-sharing').json()
        self.assertFalse(default['enabled']); self.assertIsNone(default['token'])
        for method in ('get', 'patch'):
            kwargs = {'json': {'enabled': True, 'permissions': ['visitors']}} if method == 'patch' else {}
            response = getattr(self.client, method)('/api/projects/p/public-sharing', headers={'x-test-owner': 'other'}, **kwargs)
            self.assertEqual(response.status_code, 404)

    def test_settings_persist_and_public_api_only_returns_permitted_fields(self):
        saved = self.save(permissions=['visitors']).json()
        reloaded = self.client.get('/api/projects/p/public-sharing').json()
        self.assertEqual(saved['token'], reloaded['token'])
        report = self.public(saved['token']).json()
        self.assertEqual(report['metrics'], {'visitors': 2})
        for field in ('previous', 'series', 'realtime'): self.assertNotIn(field, report)
        self.assertNotIn('secret', json.dumps(report))
        self.assertEqual(report['refresh_interval_seconds'], 15)

    def test_permissions_change_immediately_without_changing_url(self):
        token = self.save().json()['token']
        self.assertEqual(self.public(token).json()['metrics'], {'visitors': 2, 'pageviews': 2})
        changed = self.save(permissions=['realtime']).json()
        self.assertEqual(token, changed['token'])
        report = self.public(token).json()
        self.assertEqual(report['metrics'], {})
        self.assertEqual(report['realtime']['active_visitors'], 2)
        for field in ('series', 'previous'): self.assertNotIn(field, report)

    def test_private_revokes_old_links_permanently_even_after_republish(self):
        first = self.save().json()['token']
        private = self.save(enabled=False).json()
        self.assertFalse(private['enabled']); self.assertIsNone(private['token'])
        self.assertEqual(self.public(first).status_code, 404)
        second = self.save().json()['token']
        self.assertNotEqual(first, second)
        self.assertEqual(self.public(first).status_code, 404)
        self.assertEqual(self.public(second).status_code, 200)

    def test_legacy_tampered_cross_project_and_deleted_owner_rejected(self):
        token = self.save().json()['token']
        legacy = jwt.encode({'sub': 'p', 'owner': 'owner', 'aud': 'zappa-insights', 'exp': 9999999999, 'iat': 1}, self.secret, algorithm='HS256')
        self.assertEqual(self.public(legacy).status_code, 404)
        self.assertEqual(self.public(token + 'tamper').status_code, 404)
        self.assertEqual(self.public(issue(self.secret, 'other-project', 'owner', verify(self.secret, token)['sid'])).status_code, 404)
        with self.engine.begin() as db: db.execute(text("UPDATE clerk_profiles SET deleted_at='2026-01-01' WHERE clerk_id='owner'"))
        self.assertEqual(self.public(token).status_code, 404)

    def test_fresh_events_history_comparison_and_project_isolation(self):
        token = self.save().json()['token']
        first = self.public(token).json()
        self.assertEqual(first['previous'], {'visitors': 1, 'pageviews': 1})
        self.assertEqual(len(first['series']), 7)
        with self.engine.begin() as db: db.execute(text("INSERT INTO events VALUES ('p','new','pageview',:at)"), {'at': (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()})
        second = self.public(token).json()
        self.assertEqual(second['metrics'], {'visitors': 3, 'pageviews': 3})
        self.assertEqual(second['realtime']['active_visitors'], 3)

    def test_validation_rate_limits_and_ownership_transfer(self):
        for permissions in [[], ['revenue'], ['visitors', 'visitors'], ['history'], ['realtime', 'comparison']]:
            self.assertEqual(self.save(permissions=permissions).status_code, 422)
        token = self.save().json()['token']
        self.assertEqual(self.public(token, days=365).status_code, 422)
        self.limiter.allowed = False
        self.assertEqual(self.public(token).status_code, 429)
        self.limiter.allowed = True
        with self.engine.begin() as db: db.execute(text("UPDATE projects SET user_id='other' WHERE id='p'"))
        self.assertEqual(self.public(token).status_code, 404)
        transferred = self.client.get('/api/projects/p/public-sharing', headers={'x-test-owner': 'other'}).json()
        self.assertFalse(transferred['enabled'])


if __name__ == '__main__': unittest.main()
