import ast
import asyncio
import importlib.util
import json
import os
import re
import logging
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from datetime import datetime, timedelta, timezone

from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool
import waitlist_email as mail
import business_settings


class WaitlistEmailTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.engine = create_engine('sqlite://', poolclass=StaticPool, connect_args={'check_same_thread': False})
        spec = importlib.util.spec_from_file_location('email_migration', Path(__file__).parent / 'migrations/versions/0018_waitlist_email.py')
        self.migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.migration)
        with self.engine.begin() as db:
            db.execute(text('CREATE TABLE waitlist_signups(email VARCHAR(254) PRIMARY KEY,consented_at TIMESTAMP NOT NULL)'))
            with Operations.context(MigrationContext.configure(db)):
                self.migration.upgrade()
            db.execute(text('ALTER TABLE waitlist_email_outbox ADD COLUMN payload TEXT'))
            business_settings.business_table.create(db)
        self.environment = patch.dict(os.environ, {'RESEND_API_KEY': 'unit-test-key', 'RESEND_FROM_EMAIL': 'Zappa <hello@example.test>'})
        self.environment.start()
        self.calls = []

    def tearDown(self):
        self.environment.stop()
        self.engine.dispose()

    def enqueue(self, email='new@example.test'):
        with self.engine.begin() as db:
            at = datetime.now(timezone.utc)
            db.execute(text('INSERT INTO waitlist_signups VALUES (:email,:at) ON CONFLICT DO NOTHING'), {'email': email, 'at': at})
            mail.enqueue(db, email, at)

    async def send(self, payload, key, idem):
        self.calls.append((payload, key, idem))
        return 200, json.dumps({'id': 'resend-test-message'})

    def row(self):
        with self.engine.connect() as db:
            return db.execute(text('SELECT * FROM waitlist_email_outbox')).mappings().one()

    def due(self):
        with self.engine.begin() as db:
            db.execute(text('UPDATE waitlist_email_outbox SET next_attempt_at=:at'), {'at': datetime.now(timezone.utc) - timedelta(minutes=1)})

    async def test_accepted_once_and_contains_both_email_versions(self):
        self.enqueue()
        self.enqueue()
        self.assertEqual(await mail.process_pending(self.engine, self.send), 1)
        await mail.process_pending(self.engine, self.send)
        self.assertEqual(len(self.calls), 1)
        payload, _, idem = self.calls[0]
        self.assertIn('We’ll email you when early access opens.', payload['text'])
        self.assertIn('<html lang="en">', payload['html'])
        self.assertEqual(payload['to'], ['new@example.test'])
        self.assertTrue(idem.startswith('waitlist-welcome/'))
        self.assertEqual(self.row()['status'], 'sent')
        self.assertEqual(self.row()['resend_message_id'], 'resend-test-message')

    async def test_missing_credentials_preserves_queue(self):
        self.enqueue()
        with patch.dict(os.environ, {'RESEND_API_KEY': ''}):
            self.assertEqual(await mail.process_pending(self.engine, self.send), 0)
        self.assertEqual(self.row()['attempts'], 0)
        self.assertEqual(self.calls, [])

    async def test_transient_failure_retries_with_same_idempotency_key(self):
        self.enqueue()
        async def fail(payload, key, idem):
            self.calls.append((payload, key, idem))
            return 503, 'private provider diagnostic must not be saved'
        await mail.process_pending(self.engine, fail)
        self.assertEqual(self.row()['status'], 'pending')
        self.assertEqual(self.row()['last_error'], 'provider_temporary')
        self.due()
        await mail.process_pending(self.engine, self.send)
        self.assertEqual(self.calls[0][2], self.calls[1][2])
        self.assertEqual(self.row()['status'], 'sent')

    async def test_rejected_sender_does_not_retry(self):
        self.enqueue()
        async def reject(*args): return 403, 'private configuration error'
        await mail.process_pending(self.engine, reject)
        self.due()
        await mail.process_pending(self.engine, self.send)
        self.assertEqual(self.row()['status'], 'failed')
        self.assertEqual(self.row()['last_error'], 'provider_rejected')
        self.assertEqual(self.calls, [])

    async def test_uncertain_transport_retries_with_bounded_attempts(self):
        self.enqueue()
        async def timeout(*args): raise asyncio.TimeoutError()
        for _ in range(5):
            self.due()
            await mail.process_pending(self.engine, timeout)
        self.assertEqual(self.row()['status'], 'failed')
        self.assertEqual(self.row()['attempts'], 5)

    async def test_expired_idempotency_window_is_never_resent(self):
        self.enqueue()
        with self.engine.begin() as db:
            db.execute(text("UPDATE waitlist_email_outbox SET status='sending',first_attempt_at=:at"),
                {'at': datetime.now(timezone.utc) - timedelta(hours=24)})
        self.due()
        await mail.process_pending(self.engine, self.send)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.row()['status'], 'failed')

    async def test_leased_job_is_not_claimed_again(self):
        self.enqueue()
        with self.engine.begin() as db:
            db.execute(text("UPDATE waitlist_email_outbox SET status='sending',next_attempt_at=:at"),
                {'at': datetime.now(timezone.utc) + timedelta(minutes=1)})
        await mail.process_pending(self.engine, self.send)
        self.assertEqual(self.calls, [])

    async def test_existing_signups_are_not_backfilled(self):
        with self.engine.begin() as db:
            db.execute(text("INSERT INTO waitlist_signups VALUES ('historical@example.test',CURRENT_TIMESTAMP)"))
        await mail.process_pending(self.engine, self.send)
        self.assertEqual(self.calls, [])

    async def test_competing_dispatchers_only_send_once(self):
        self.enqueue()
        async def slow_send(payload, key, idem):
            await asyncio.sleep(0)
            return await self.send(payload, key, idem)
        await asyncio.gather(mail.process_pending(self.engine, slow_send), mail.process_pending(self.engine, slow_send))
        self.assertEqual(len(self.calls), 1)

    async def test_worker_uses_async_fetch_with_server_only_headers(self):
        tree = ast.parse((Path(__file__).parent / 'cloudflare_main.py').read_text())
        node = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'send_waitlist_email')
        async def fetch(url, **kwargs):
            self.assertEqual(url, 'https://api.resend.com/emails')
            self.assertEqual(kwargs['headers']['Authorization'], 'Bearer private-test')
            self.assertEqual(kwargs['headers']['Idempotency-Key'], 'stable-key')
            self.assertEqual(kwargs['redirect'], 'manual')
            self.assertEqual(json.loads(kwargs['body']), {'to': ['test@example.test']})
            async def body(): return '{"id":"worker-message"}'
            return SimpleNamespace(status=200, text=body)
        namespace = {'asyncio': asyncio, 'json': json, 'worker_fetch': fetch}
        exec(compile(ast.Module(body=[node], type_ignores=[]), 'worker-mail', 'exec'), namespace)
        self.assertEqual(await namespace['send_waitlist_email']({'to': ['test@example.test']}, 'private-test', 'stable-key'), (200, '{"id":"worker-message"}'))

    async def test_migration_downgrade_preserves_signups(self):
        self.enqueue()
        with self.engine.begin() as db:
            with Operations.context(MigrationContext.configure(db)):
                self.migration.downgrade()
            self.assertEqual(db.execute(text('SELECT COUNT(*) FROM waitlist_signups')).scalar(), 1)

    async def test_real_signup_handler_normalizes_and_deduplicates(self):
        # Compile the actual handler/model in a minimal app, isolating unrelated
        # PostgreSQL analytics services while exercising the real route source.
        source = ast.parse((Path(__file__).parent / 'main.py').read_text(encoding='utf-8'))
        nodes = [node for node in source.body if isinstance(node, (ast.ClassDef, ast.AsyncFunctionDef)) and
                 node.name in ('WaitlistInput', 'join_waitlist')]
        app = FastAPI()
        app.state.waitlist_email_send = self.send
        namespace = {'app': app, 'BaseModel': BaseModel, 'Field': Field, 'HTTPException': HTTPException,
            'engine': self.engine, 'text': text, 'waitlist_email': mail, 're': re, 'logging': logging,
            'email_flows': SimpleNamespace(ensure_member=lambda *args: {'manage_token':'a'*64}),
            'now': lambda: datetime.now(timezone.utc), 'digest': lambda value: value,
            'limiter': SimpleNamespace(consume=lambda *args: True)}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), 'main_waitlist_route', 'exec'), namespace)
        with TestClient(app) as client:
            payload = {'email': ' New@Example.Test ', 'consent': True}
            self.assertEqual(client.post('/api/waitlist', json=payload).status_code, 202)
            self.assertEqual(client.post('/api/waitlist', json=payload).status_code, 202)
            self.assertEqual(client.post('/api/waitlist', json={'email': 'reject@example.test', 'consent': False}).status_code, 422)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.row()['email'], 'new@example.test')
        async def unavailable(*args): return 503, 'private'
        app.state.waitlist_email_send = unavailable
        with TestClient(app) as client:
            self.assertEqual(client.post('/api/waitlist', json={'email': 'outage@example.test', 'consent': True}).status_code, 202)
        with self.engine.connect() as db:
            self.assertEqual(db.execute(text("SELECT status FROM waitlist_email_outbox WHERE email='outage@example.test'")).scalar_one(), 'pending')


if __name__ == '__main__':
    unittest.main()
