"""Isolated admin API, real JWT verification, migration and Clerk sync checks."""
import ast
import csv
import importlib.util
import io
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
import unittest

from alembic.migration import MigrationContext
from alembic.operations import Operations
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
import httpx
import jwt
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.pool import StaticPool

from admin import AdminService, csv_cell
from admin_identity import (ClerkDirectory, process_webhook, record_activity,
                            synchronize, upsert_profile, utcnow)


def apply_migration(db, direction='upgrade'):
    spec = importlib.util.spec_from_file_location('admin_migration', Path(__file__).parent / 'migrations/versions/0016_admin_profiles.py')
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    with Operations.context(MigrationContext.configure(db)):
        getattr(migration, direction)()


def user(user_id, name='Example User', age=4, *, methods=None, now=None):
    now = now or utcnow()
    return {'id': user_id, 'first_name': name, 'last_name': '', 'username': None,
            'created_at': int((now - timedelta(days=age)).timestamp() * 1000),
            'updated_at': int((now - timedelta(minutes=1)).timestamp() * 1000),
            'last_sign_in_at': None,
            'primary_email_address_id': 'email_1',
            'email_addresses': [{'id': 'email_1', 'email_address': user_id + '@example.com'}],
            'external_accounts': [{'provider': method} for method in (methods or [])],
            'password_enabled': False}


class StorageTest(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite://', poolclass=StaticPool, connect_args={'check_same_thread': False})
        self.now = utcnow()
        with self.engine.begin() as db:
            db.execute(text('''CREATE TABLE clerk_profiles(clerk_id TEXT PRIMARY KEY,
                display_handle TEXT NOT NULL,created_at TIMESTAMP NOT NULL,deleted_at TIMESTAMP)'''))
            db.execute(text('''CREATE TABLE projects(id TEXT PRIMARY KEY,name TEXT,domain TEXT,
                user_id TEXT,verified_at TIMESTAMP,retention_days INTEGER)'''))
            db.execute(text('''CREATE TABLE events(project_id TEXT,id TEXT,name TEXT,
                occurred_at TEXT,visitor_id TEXT,path TEXT)'''))
            db.execute(text('CREATE TABLE rate_limits(bucket TEXT PRIMARY KEY,window_start INTEGER,hits INTEGER)'))
            apply_migration(db)

    def tearDown(self):
        self.engine.dispose()


class AdminApiTests(StorageTest):
    paths = ['/api/admin/access', '/api/admin/overview', '/api/admin/users',
             '/api/admin/users/export.csv', '/api/admin/users/user_alice',
             '/api/admin/projects', '/api/admin/system']

    @classmethod
    def setUpClass(cls):
        cls.private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        # Execute the repository's actual verifier in isolation; no live API,
        # secrets, JWKS/network access, or production database is imported.
        tree = ast.parse(Path(__file__).with_name('main.py').read_text(encoding='utf-8'))
        fn = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'verify_clerk_token')
        jwks_url = 'https://clerk.example/.well-known/jwks.json'
        context = {'jwt': jwt, 'HTTPException': HTTPException, 'CLERK_ISSUER': 'https://clerk.example',
                   'CLERK_AUTHORIZED_PARTIES': ('https://www.zappa.in',),
                   '_jwks_url_cached': jwks_url, 'clerk_jwks_url': lambda: jwks_url,
                   '_jwks_client': SimpleNamespace(get_signing_key_from_jwt=lambda token: SimpleNamespace(key=cls.private.public_key()))}
        exec(compile(ast.Module(body=[fn], type_ignores=[]), '<actual-clerk-verifier>', 'exec'), context)
        cls.verifier = staticmethod(context['verify_clerk_token'])

    def setUp(self):
        super().setUp()
        with self.engine.begin() as db:
            for value in [user('user_admin', 'Admin', 20, now=self.now),
                          user('user_alice', 'Alice', 4, methods=['oauth_google'], now=self.now),
                          user('user_never', 'Never Signed In', 1, now=self.now)]:
                upsert_profile(db, value)
            record_activity(db, 'user_alice', self.now - timedelta(hours=2))
            db.execute(text("INSERT INTO projects VALUES ('p1','First','one.example','user_alice',:at,30),('p2','Second','two.example','user_alice',NULL,90),('p3','Third','three.example','user_admin',NULL,7)"), {'at': self.now})
            for index, project in enumerate(['p1', 'p1', 'p1', 'p2', 'p2']):
                db.execute(text("INSERT INTO events VALUES (:p,:id,'pageview',:at,'private-visitor-identity','/private-customer-page')"),
                           {'p': project, 'id': str(index), 'at': self.now.isoformat()})
            db.execute(text("INSERT INTO admin_identity_sync(id,status,last_synced_at,clerk_total) VALUES ('clerk','ready',:at,3)"), {'at': self.now})
        self.allowed = 'user_admin'
        service = AdminService(self.engine, allowlist=lambda: self.allowed,
            system_snapshot=lambda: {'retention_enabled': True, 'retention_interval_hours': 24}, clock=lambda: self.now)
        self.service = service
        app = FastAPI()
        verifier = self.verifier

        async def session(request: Request):
            authorization = request.headers.get('authorization', '')
            if not authorization.lower().startswith('bearer '):
                raise HTTPException(401, 'Sign in required')
            claims = verifier(authorization[7:])
            return {'id': claims['sub']}
        service.install(app, session)
        self.client = TestClient(app)
        self.admin = {'authorization': 'Bearer ' + self.token('user_admin')}
        self.regular = {'authorization': 'Bearer ' + self.token('user_alice')}

    def tearDown(self):
        self.client.close()
        super().tearDown()

    def token(self, subject, **overrides):
        now = utcnow()
        claims = {'sub': subject, 'iss': 'https://clerk.example', 'exp': now + timedelta(minutes=5),
                  'nbf': now - timedelta(seconds=5), 'azp': 'https://www.zappa.in'}
        claims.update(overrides)
        return jwt.encode(claims, self.private, algorithm='RS256')

    def test_every_admin_endpoint_denies_anonymous_and_verified_non_admin(self):
        for path in self.paths:
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 401)
                self.assertEqual(self.client.get(path, headers=self.regular).status_code, 403)
                self.assertEqual(self.client.get(path, headers=self.admin).status_code, 200)
        # Dependencies run before filter validation: validation does not create
        # a permissions side channel for ordinary signed-in accounts.
        self.assertEqual(self.client.get('/api/admin/users?sort=DROP&page_size=999', headers=self.regular).status_code, 403)

    def test_missing_allowlist_fails_closed_and_ids_are_exact(self):
        for value in ('', 'user_admin_suffix', 'user_ad', 'admin@example.com'):
            self.allowed = value
            self.assertEqual(self.client.get('/api/admin/access', headers=self.admin).status_code, 403)
        self.allowed = ' user_admin , user_other '
        self.assertEqual(self.client.get('/api/admin/access', headers=self.admin).status_code, 200)

    def test_forged_expired_wrong_issuer_and_project_tokens_cannot_grant_admin(self):
        forged = jwt.encode({'sub': 'user_admin', 'role': 'admin'}, key='', algorithm='none')
        attempts = [forged, 'zp_live_project_only_key', self.token('user_admin', iss='https://attacker.example'),
                    self.token('user_admin', azp='https://attacker.example'),
                    self.token('user_admin', exp=utcnow() - timedelta(minutes=1))]
        for token in attempts:
            for path in self.paths:
                with self.subTest(token=token[:12], path=path):
                    self.assertEqual(self.client.get(path, headers={'authorization': 'Bearer ' + token}).status_code, 401)
        self.assertEqual(self.client.get('/api/admin/users', headers={'x-zappa-api-key': 'zp_live_project_key', 'x-admin': 'true'}).status_code, 401)

    def test_read_only_routes_and_private_responses(self):
        for path in self.paths:
            response = self.client.get(path, headers=self.admin)
            self.assertIn('no-store', response.headers['cache-control'])
            self.assertNotIn('private-visitor-identity', response.text)
            self.assertNotIn('/private-customer-page', response.text)
            for method in ('post', 'patch', 'delete'):
                self.assertEqual(getattr(self.client, method)(path, headers=self.admin).status_code, 405)

    def test_aggregate_counts_never_multiply_joined_projects_and_events(self):
        overview = self.client.get('/api/admin/overview', headers=self.admin).json()
        self.assertEqual(overview['users'], {'total': 3, 'new_today': 0, 'new_7d': 2, 'new_30d': 3, 'active_7d': 1})
        self.assertEqual(overview['projects_total'], 3)
        self.assertEqual(overview['retained_events_total'], 5)
        self.assertEqual(sum(day['count'] for day in overview['signup_series']), 3)
        rows = self.client.get('/api/admin/users?sort=event_count', headers=self.admin).json()['rows']
        self.assertEqual(rows[0]['id'], 'user_alice')
        self.assertEqual((rows[0]['project_count'], rows[0]['event_count']), (2, 5))
        never = next(row for row in rows if row['id'] == 'user_never')
        self.assertEqual((never['project_count'], never['event_count']), (0, 0))
        self.assertIsNone(never['last_sign_in_at'])
        self.assertIsNone(rows[0]['signup_method'])
        self.assertEqual(rows[0]['available_methods'], ['oauth_google'])

    def test_identity_metrics_are_not_zero_or_exact_when_mirror_is_incomplete(self):
        with self.engine.begin() as db:
            db.execute(text('DELETE FROM admin_identity_sync'))
        pending = self.client.get('/api/admin/overview', headers=self.admin).json()
        self.assertEqual(pending['identity_sync']['status'], 'pending')
        self.assertIsNone(pending['users']['total'])
        self.assertIsNone(pending['users']['new_today'])
        self.assertEqual(pending['signup_series'], [])
        users = self.client.get('/api/admin/users', headers=self.admin).json()
        self.assertEqual(users['identity_sync']['status'], 'pending')
        with self.engine.begin() as db:
            db.execute(text("INSERT INTO admin_identity_sync(id,status,last_synced_at,clerk_total) VALUES ('clerk','ready',:at,3)"), {'at': self.now - timedelta(hours=2)})
        self.assertEqual(self.client.get('/api/admin/overview', headers=self.admin).json()['identity_sync']['status'], 'stale')
        with self.engine.begin() as db:
            db.execute(text("UPDATE admin_identity_sync SET last_synced_at=:at,clerk_total=4"), {'at': self.now})
        mismatch = self.client.get('/api/admin/overview', headers=self.admin).json()
        self.assertIsNone(mismatch['users']['total'])
        self.assertEqual(mismatch['identity_sync']['local_total'], 3)

    def test_users_search_filter_sort_pagination_and_csv_have_matching_scope(self):
        query = '/api/admin/users?q=alice&method=oauth_google&active=7d&sort=event_count&order=desc'
        page = self.client.get(query + '&page_size=1', headers=self.admin).json()
        self.assertEqual(page['total'], 1)
        self.assertEqual(page['rows'][0]['id'], 'user_alice')
        exported = self.client.get(query.replace('/users?', '/users/export.csv?'), headers=self.admin)
        rows = list(csv.DictReader(io.StringIO(exported.content.decode('utf-8-sig'))))
        self.assertEqual([row['id'] for row in rows], [row['id'] for row in page['rows']])
        self.assertEqual(self.client.get('/api/admin/users?page_size=1&page=2&sort=name&order=asc', headers=self.admin).json()['rows'][0]['id'], 'user_alice')
        self.assertEqual(self.client.get('/api/admin/users?method=all', headers=self.admin).json()['total'], 3)
        self.assertEqual(self.client.get('/api/admin/users?method=unknown', headers=self.admin).json()['total'], 2)
        self.assertEqual(self.client.get('/api/admin/users?signup_from=2026-12-30&signup_to=2026-12-01', headers=self.admin).status_code, 422)
        for query in ('page_size=101', 'page=0', 'sort=secret', 'order=DROP', 'active=bad', 'method=x%27'):
            self.assertEqual(self.client.get('/api/admin/users?' + query, headers=self.admin).status_code, 422)
        self.assertEqual(self.client.get('/api/admin/users?q=%25', headers=self.admin).json()['total'], 0)

    def test_csv_formula_injection_is_neutralized_and_export_is_bounded(self):
        with self.engine.begin() as db:
            db.execute(text("UPDATE clerk_profiles SET full_name='=HYPERLINK(1)',email='+formula@example.com' WHERE clerk_id='user_alice'"))
        response = self.client.get('/api/admin/users/export.csv?q=formula', headers=self.admin)
        row = next(csv.DictReader(io.StringIO(response.content.decode('utf-8-sig'))))
        self.assertTrue(row['name'].startswith("'="))
        self.assertTrue(row['email'].startswith("'+"))
        for value in ('=a', ' +a', '\t=a', '\rmalice', '@SUM(1)', '-cmd'):
            self.assertTrue(csv_cell(value).startswith("'"))
        from unittest.mock import patch
        with patch('admin.EXPORT_LIMIT', 1):
            self.assertEqual(self.client.get('/api/admin/users/export.csv', headers=self.admin).status_code, 413)

    def test_detail_and_project_table_are_paginated_and_only_aggregate_site_data(self):
        detail = self.client.get('/api/admin/users/user_alice?page_size=1', headers=self.admin).json()
        self.assertEqual(detail['projects_total'], 2)
        self.assertEqual(len(detail['projects']), 1)
        self.assertEqual(detail['projects'][0]['event_count'], 3)
        self.assertEqual(self.client.get('/api/admin/users/missing', headers=self.admin).status_code, 404)
        projects = self.client.get('/api/admin/projects?verified=yes', headers=self.admin).json()
        self.assertEqual(projects['total'], 1)
        self.assertEqual(projects['rows'][0]['domain'], 'one.example')
        self.assertEqual(projects['rows'][0]['owner']['id'], 'user_alice')
        self.assertEqual(self.client.get('/api/admin/projects?q=two.example', headers=self.admin).json()['total'], 1)
        for query in ('sort=secret', 'verified=bad', 'order=DROP'):
            self.assertEqual(self.client.get('/api/admin/projects?' + query, headers=self.admin).status_code, 422)

    def test_system_health_does_not_invent_historical_error_totals(self):
        with self.engine.begin() as db:
            db.execute(text("INSERT INTO rate_limits VALUES ('private-bucket-id',:at,900)"), {'at': int(self.now.timestamp()) // 60 * 60})
        result = self.client.get('/api/admin/system', headers=self.admin).json()
        self.assertEqual(result['rate_limits']['observed_buckets'], 1)
        self.assertFalse(result['ingestion_errors']['available'])
        self.assertIsNone(result['retention']['last_run_at'])
        self.assertIn('instance', result['retention']['scope'])
        self.assertNotIn('private-bucket-id', json.dumps(result))
        self.assertNotIn('failed_jobs', result)


class IdentitySyncTests(StorageTest):
    def test_verified_delivery_count_tracks_membership_and_ignores_replays(self):
        with self.engine.begin() as db:
            db.execute(text("INSERT INTO admin_identity_sync(id,status,clerk_total) VALUES ('clerk','ready',0)"))
            db.execute(text("INSERT INTO clerk_profiles(clerk_id,display_handle,created_at) VALUES ('user_new','New',:at)"), {'at': self.now})
            created = {'type': 'user.created', 'data': user('user_new', now=self.now)}
            process_webhook(db, created, 'created')
            process_webhook(db, created, 'created')
            process_webhook(db, created, 'duplicate_payload')
            self.assertEqual(db.execute(text('SELECT clerk_total FROM admin_identity_sync')).scalar_one(), 1)
            process_webhook(db, {'type': 'user.deleted', 'timestamp': 1, 'data': {'id': 'user_new'}}, 'stale_delete')
            self.assertEqual(db.execute(text('SELECT clerk_total FROM admin_identity_sync')).scalar_one(), 1)
            deleted = {'type': 'user.deleted', 'timestamp': int(self.now.timestamp()*1000), 'data': {'id': 'user_new'}}
            process_webhook(db, deleted, 'deleted')
            process_webhook(db, deleted, 'deleted_again')
            process_webhook(db, created, 'late_create')
            process_webhook(db, {**deleted, 'data': {'id': 'user_unknown'}}, 'unknown_delete')
            self.assertEqual(db.execute(text('SELECT clerk_total FROM admin_identity_sync')).scalar_one(), 0)

    def test_webhook_replay_out_of_order_and_deletion_never_resurrect_identity(self):
        original = user('user_one', 'First', now=self.now)
        with self.engine.begin() as db:
            event = {'type': 'user.created', 'data': original}
            self.assertTrue(process_webhook(db, event, 'evt_created'))
            self.assertFalse(process_webhook(db, event, 'evt_created'))
            newer = {**original, 'first_name': 'Newer', 'updated_at': original['updated_at'] + 1000}
            process_webhook(db, {'type': 'user.updated', 'data': newer}, 'evt_newer')
            process_webhook(db, event, 'evt_older')
            self.assertEqual(db.execute(text("SELECT full_name FROM clerk_profiles WHERE clerk_id='user_one'")).scalar_one(), 'Newer')
            deleted = {'type': 'user.deleted', 'timestamp': int(self.now.timestamp() * 1000), 'data': {'id': 'user_one'}}
            process_webhook(db, deleted, 'evt_deleted')
            upsert_profile(db, newer)
            row = db.execute(text("SELECT * FROM clerk_profiles WHERE clerk_id='user_one'")).mappings().one()
            self.assertIsNotNone(row['deleted_at'])
            self.assertIsNone(row['email'])
            self.assertIsNone(row['full_name'])
            self.assertEqual(db.execute(text('SELECT COUNT(*) FROM clerk_webhook_receipts')).scalar_one(), 4)

    def test_unknown_deleted_account_is_tombstoned_before_a_late_create(self):
        with self.engine.begin() as db:
            process_webhook(db, {'type': 'user.deleted', 'data': {'id': 'user_late'}}, 'evt_delete', delivery_timestamp=str(int(self.now.timestamp())))
            upsert_profile(db, user('user_late', now=self.now))
            self.assertIsNotNone(db.execute(text("SELECT deleted_at FROM clerk_profiles WHERE clerk_id='user_late'")).scalar_one())

    def test_activity_is_throttled_and_sync_preserves_local_activity_and_first_observed(self):
        with self.engine.begin() as db:
            first = user('user_active', now=self.now)
            upsert_profile(db, first)
            created = db.execute(text("SELECT created_at FROM clerk_profiles WHERE clerk_id='user_active'")).scalar_one()
            record_activity(db, 'user_active', self.now)
            record_activity(db, 'user_active', self.now + timedelta(seconds=20))
            upsert_profile(db, {**first, 'updated_at': first['updated_at'] + 1000})
            row = db.execute(text("SELECT * FROM clerk_profiles WHERE clerk_id='user_active'")).mappings().one()
            self.assertEqual(row['created_at'], created)
            self.assertEqual(str(row['last_app_activity_at']), str(self.now))

    def test_full_pagination_includes_never_signed_in_users_and_reconciles_counts(self):
        values = [user('user_' + str(index), now=self.now) for index in range(101)]
        offsets = []
        class Directory:
            def count(self): return 101
            def page(self, offset, limit):
                offsets.append(offset)
                return values[offset:offset + limit]
        result = synchronize(self.engine, Directory())
        self.assertEqual(result, {'status': 'ready', 'clerk_total': 101, 'local_total': 101})
        self.assertEqual(offsets, [0, 100])
        with self.engine.connect() as db:
            self.assertEqual(db.execute(text('SELECT COUNT(*) FROM clerk_profiles WHERE last_sign_in_at IS NULL AND deleted_at IS NULL')).scalar_one(), 101)

    def test_failed_or_incomplete_sync_never_claims_zero_or_deletes_existing_users(self):
        with self.engine.begin() as db:
            upsert_profile(db, user('user_existing', now=self.now))
        class Incomplete:
            def count(self): return 5
            def page(self, offset, limit): return []
        with self.assertRaises(ValueError): synchronize(self.engine, Incomplete())
        with self.engine.connect() as db:
            self.assertEqual(db.execute(text('SELECT COUNT(*) FROM clerk_profiles WHERE deleted_at IS NULL')).scalar_one(), 1)
            row = db.execute(text('SELECT * FROM admin_identity_sync')).mappings().one()
            self.assertEqual(row['status'], 'unavailable')
            self.assertIsNone(row['clerk_total'])

    def test_atomic_sync_claim_refuses_another_fresh_run(self):
        with self.engine.begin() as db:
            db.execute(text("INSERT INTO admin_identity_sync(id,status,started_at) VALUES ('clerk','running',:at)"), {'at': self.now})
        class NeverCalled:
            def count(self): raise AssertionError('A competing claim must not call Clerk')
        with self.assertRaisesRegex(ValueError, 'already running'):
            synchronize(self.engine, NeverCalled())

    def test_full_sync_reconciles_deleted_accounts_but_retains_newer_webhook(self):
        with self.engine.begin() as db:
            upsert_profile(db, user('user_removed', now=self.now))
        class Empty:
            def count(self): return 0
            def page(self, offset, limit): return []
        result = synchronize(self.engine, Empty())
        self.assertEqual(result['local_total'], 0)
        with self.engine.connect() as db:
            row = db.execute(text("SELECT * FROM clerk_profiles WHERE clerk_id='user_removed'")).mappings().one()
            self.assertIsNotNone(row['deleted_at'])
            self.assertIsNone(row['email'])

    def test_clerk_transport_is_bounded_no_redirects_and_count_shape_is_checked(self):
        calls = []
        def respond(request):
            calls.append(request)
            if request.url.path.endswith('/count'):
                return httpx.Response(200, json={'total_count': 1})
            return httpx.Response(200, json=[user('user_one', now=self.now)])
        with ClerkDirectory('test-only-secret', transport=httpx.MockTransport(respond)) as directory:
            self.assertEqual(directory.count(), 1)
            self.assertEqual(len(directory.page(0)), 1)
        self.assertEqual(calls[1].url.params['limit'], '100')
        self.assertEqual(calls[1].url.params['order_by'], '+created_at')
        self.assertEqual(calls[0].headers['authorization'], 'Bearer test-only-secret')

    def test_migration_downgrade_preserves_original_profile_identity(self):
        with self.engine.begin() as db:
            upsert_profile(db, user('user_survives', now=self.now))
            apply_migration(db, 'downgrade')
            columns = {column['name'] for column in inspect(db).get_columns('clerk_profiles')}
            self.assertEqual(columns, {'clerk_id', 'display_handle', 'created_at', 'deleted_at'})
            self.assertEqual(db.execute(text('SELECT clerk_id FROM clerk_profiles')).scalar_one(), 'user_survives')


if __name__ == '__main__':
    unittest.main()
