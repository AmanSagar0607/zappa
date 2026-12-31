"""Exercise real FastAPI startup with request-only Hyperdrive properties."""
import json
from pathlib import Path
import subprocess
import sys
import unittest


class WorkerStartupTests(unittest.TestCase):
    def test_routes_prebuild_without_io_and_connections_resolve_per_request(self):
        script = r'''
import asyncio, json, os, socket, sys, types
from unittest.mock import patch
import pg8000

phase = {'request': False, 'host': 'request-one.internal'}
class Hyperdrive:
    def __getattr__(self, name):
        if not phase['request']:
            raise AssertionError('Hyperdrive accessed during startup: ' + name)
        return {'host': phase['host'], 'user': 'test-user', 'password': 'test-password',
                'database': 'test-db', 'port': 5432}[name]
bindings = types.SimpleNamespace(HYPERDRIVE=Hyperdrive(),
    CLERK_ISSUER='https://issuer.example',
    CLERK_AUTHORIZED_PARTIES='https://app.example',
    FRONTEND_URL='https://app.example', SHARE_CARD_SECRET='x'*40,
    ADMIN_CLERK_USER_IDS='user_owner', CLERK_SECRET_KEY='test-only',
    RESEND_API_KEY='test-resend-only', RESEND_FROM_EMAIL='Zappa <hello@example.test>')
workers = types.ModuleType('workers')
workers.env = bindings
workers.WorkerEntrypoint = type('WorkerEntrypoint', (), {})
async def forbidden_fetch(*args, **kwargs):
    raise AssertionError('Network fetch during startup')
workers.fetch = forbidden_fetch
workers.Response = types.SimpleNamespace(json=lambda body, **kwargs: body)
workers.asgi = types.SimpleNamespace()
sys.modules['workers'] = workers
with patch.object(socket.socket, 'connect', side_effect=AssertionError('Socket during startup')), \
     patch.object(pg8000, 'connect', side_effect=AssertionError('Database during startup')):
    import cloudflare_main as adapter

import main
from sqlalchemy.pool import NullPool
assert isinstance(main.engine.pool, NullPool)
assert adapter.application is main.app
paths = {route.path for route in main.app.routes}
assert {'/health', '/internal/events/geo', '/api/admin/overview', '/api/projects'} <= paths
assert main.CLERK_ISSUER == 'https://issuer.example'
assert main.CLERK_AUTHORIZED_PARTIES == ('https://app.example',)
assert os.environ['SHARE_CARD_SECRET'] == 'x'*40
assert main.app.state.worker_db_lock is adapter.lock
assert os.environ['RESEND_API_KEY'] == 'test-resend-only'
assert os.environ['RESEND_FROM_EMAIL'] == 'Zappa <hello@example.test>'
assert main.app.state.waitlist_email_send is adapter.send_waitlist_email

# The SQLAlchemy driver hook must read the current request's binding each
# time, rather than preserving a socket or credentials from module startup.
class StopBeforeSocket(Exception): pass
connections = []
def connect(*args, **params):
    connections.append(params)
    raise StopBeforeSocket()
phase['request'] = True
for host in ['request-one.internal', 'request-two.internal']:
    phase['host'] = host
    with patch.object(main.engine.dialect.loaded_dbapi, 'connect', side_effect=connect):
        try: main.engine.connect()
        except StopBeforeSocket: pass
assert [p['host'] for p in connections] == ['request-one.internal', 'request-two.internal']
assert all(p['user'] == 'test-user' and p['database'] == 'test-db' for p in connections)
assert all(p['ssl_context'] is False for p in connections)
assert main.engine.url.host is None
print(json.dumps({'routes': len(paths), 'connections': len(connections)}))
'''
        result = subprocess.run([sys.executable, '-c', script], cwd=Path(__file__).parent,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertGreater(data['routes'], 50)
        self.assertEqual(data['connections'], 2)


if __name__ == '__main__':
    unittest.main()
