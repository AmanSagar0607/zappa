"""Cloudflare Python Worker adapter for the existing FastAPI application."""
import asyncio
import os
from workers import WorkerEntrypoint, asgi, env as worker_env

# Preload heavy dependencies into the deployment snapshot, outside request CPU time.
import fastapi
import pydantic
import sqlalchemy
import httpx
import jwt
import svix.webhooks
import cryptography.fernet
import stripe
import ua_parser
import pg8000


import json
import time
from workers import fetch as worker_fetch, Response

_jwks_data = None
_jwks_expires = 0.0
_jwks_last_refresh = 0.0
_jwks_url = None

class WorkerJwksClient(jwt.PyJWKClient):
    """Keep PyJWT validation while fetching public keys asynchronously."""
    def __init__(self, url, data):
        super().__init__(url, cache_jwk_set=True, lifespan=300)
        self.data = data

    def fetch_data(self):
        if self.jwk_set_cache is not None:
            self.jwk_set_cache.put(self.data)
        return self.data

async def prepare_clerk_keys(request):
    global _jwks_data, _jwks_expires, _jwks_last_refresh, _jwks_url
    import main
    authorization = request.headers.get('authorization', '')
    token = authorization[7:].strip() if authorization.lower().startswith('bearer ') else None
    if not token:
        from http.cookies import SimpleCookie
        try:
            cookies = SimpleCookie(request.headers.get('cookie', ''))
            token = cookies['__session'].value if '__session' in cookies else None
        except Exception:
            return
    if not token:
        return
    try:
        header = jwt.get_unverified_header(token)
    except jwt.InvalidTokenError:
        return
    if header.get('alg') != 'RS256' or not isinstance(header.get('kid'), str):
        return
    url = main.clerk_jwks_url()
    if not main.CLERK_ISSUER or not main.CLERK_AUTHORIZED_PARTIES or not url.startswith('https://'):
        return
    now = time.monotonic()
    missing_key = _jwks_data is not None and not any(k.get('kid') == header['kid'] for k in _jwks_data['keys'])
    if _jwks_data is None or _jwks_url != url or now >= _jwks_expires or (missing_key and now - _jwks_last_refresh >= 30):
        response = await asyncio.wait_for(worker_fetch(url, headers={'Accept': 'application/json', 'User-Agent': 'Zappa-API/1.0'}, redirect='manual'), timeout=5)
        if response.status != 200:
            raise RuntimeError('JWKS endpoint unavailable')
        body = await response.text()
        if len(body) > 65536:
            raise ValueError('JWKS response too large')
        data = json.loads(body)
        if not isinstance(data, dict) or not isinstance(data.get('keys'), list) or not 1 <= len(data['keys']) <= 20:
            raise ValueError('Invalid JWKS')
        jwt.PyJWKSet.from_dict(data)
        _jwks_data, _jwks_url = data, url
        _jwks_expires, _jwks_last_refresh = now + 300, now
        main._jwks_client = WorkerJwksClient(url, data)
        main._jwks_url_cached = url

class RequestContextLock:
    """Serialize sync database I/O without sharing Futures across requests."""
    def __init__(self):
        self.busy = False

    async def __aenter__(self):
        while self.busy:
            await asyncio.sleep(0.025)
        self.busy = True
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        self.busy = False
        return False

lock = RequestContextLock()
def configure_environment(bindings):
    """Load text bindings; Hyperdrive connection details are request-scoped."""
    # This creates only an unconnected NullPool engine. Actual credentials and
    # the request-owned Hyperdrive host are supplied by do_connect below.
    os.environ['DATABASE_URL'] = 'postgresql+pg8000://'
    os.environ['Zappa_WORKER'] = '1'
    for key in ('FRONTEND_URL', 'PUBLIC_API_URL', 'GITHUB_CLIENT_ID', 'GITHUB_CLIENT_SECRET', 'GITHUB_APP_SLUG', 'GITHUB_APP_CLIENT_ID', 'GITHUB_APP_CLIENT_SECRET', 'GITHUB_APP_TOKEN_KEY', 'Zappa_PUBLIC_ORIGIN', 'COOKIE_SECURE', 'VERCEL_INTEGRATION_SLUG', 'VERCEL_INTEGRATION_CLIENT_ID', 'VERCEL_INTEGRATION_CLIENT_SECRET', 'VERCEL_TOKEN_KEY', 'CLERK_ISSUER', 'CLERK_JWKS_URL', 'CLERK_AUTHORIZED_PARTIES', 'CLERK_WEBHOOK_SECRET', 'GEO_FORWARD_SECRET', 'GEO_CF_HMAC_SECRET', 'SHARE_CARD_SECRET', 'ADMIN_CLERK_USER_IDS', 'CLERK_SECRET_KEY'):
        value = getattr(bindings, key, None)
        if value is not None: os.environ[key] = str(value)
    for key in ('RESEND_API_KEY', 'RESEND_FROM_EMAIL', 'RESEND_WEBHOOK_SECRET', 'RESEND_DELIVERY_ENABLED', 'SUPPORT_INBOX_TO', 'EMAIL_POSTAL_ADDRESS'):
        value = getattr(bindings, key, None)
        if value is not None: os.environ[key] = str(value)


# Build FastAPI routes outside the incoming request CPU budget.
# workers.env supports global binding access; network I/O stays in handlers.
configure_environment(worker_env)
from main import app as application, engine as database_engine
application.state.worker_db_lock = lock


async def send_waitlist_email(payload, key, idempotency_key):
    response = await asyncio.wait_for(worker_fetch('https://api.resend.com/emails',
        method='POST', headers={'Authorization': 'Bearer ' + key,
            'Content-Type': 'application/json', 'Idempotency-Key': idempotency_key},
        body=json.dumps(payload), redirect='manual'), timeout=5)
    return response.status, await response.text()


application.state.waitlist_email_send = send_waitlist_email


@sqlalchemy.event.listens_for(database_engine, 'do_connect')
def configure_database_connection(dialect, connection_record, args, params):
    # Hyperdrive.host cannot be read in global scope. Resolve all connection
    # properties when SQLAlchemy opens a socket inside a request/cron handler.
    db = worker_env.HYPERDRIVE
    params.update(user=str(db.user), password=str(db.password),
                  database=str(db.database), host=str(db.host),
                  port=int(db.port), ssl_context=False)



async def synchronize_admin_directory():
    """Fetch with Workers I/O, then reconcile through the shared database code."""
    from admin_identity import synchronize
    import main
    key = os.getenv('CLERK_SECRET_KEY', '')
    if not key:
        raise RuntimeError('Clerk directory credential is not configured')

    async def read(path):
        response = await asyncio.wait_for(worker_fetch(
            'https://api.clerk.com/v1/' + path,
            headers={'Authorization': 'Bearer ' + key, 'Accept': 'application/json'},
            redirect='manual'), timeout=15)
        if response.status != 200:
            raise RuntimeError('Clerk directory request failed')
        body = await response.text()
        if len(body) > 8_000_000:
            raise ValueError('Clerk directory page exceeds the synchronization bound')
        return json.loads(body)

    before = await read('users/count')
    count = before.get('total_count') if isinstance(before, dict) else None
    if type(count) is not int or not 0 <= count <= 10_000:
        raise ValueError('Clerk directory count exceeds the synchronization bound')
    users = []
    for offset in range(0, count, 100):
        page = await read(f'users?limit=100&offset={offset}&order_by=%2Bcreated_at')
        if not isinstance(page, list) or len(page) > 100:
            raise ValueError('Invalid Clerk directory page')
        users.extend(page)
    after = await read('users/count')
    if after != before or len(users) != count:
        raise ValueError('Clerk directory changed during synchronization')

    class Snapshot:
        def count(self): return count
        def page(self, offset, limit): return users[offset:offset + limit]

    return synchronize(main.engine, Snapshot(), max_users=10_000)


async def worker_application(scope, receive, send):
    # Workers drives ASGI lifespan for every request; maintenance runs by Cron.
    if scope['type'] == 'lifespan':
        while True:
            message = await receive()
            if message['type'] == 'lifespan.startup':
                await send({'type': 'lifespan.startup.complete'})
            elif message['type'] == 'lifespan.shutdown':
                await send({'type': 'lifespan.shutdown.complete'})
                return
    else:
        await application(scope, receive, send)


class Default(WorkerEntrypoint):
    async def fetch(self, request):
        # Hyperdrive's synchronous sockets must not be shared across requests.
        async with lock:
            try:
                await prepare_clerk_keys(request)
            except Exception as exc:
                import logging
                message = str(exc).lower()
                categories = [name for name in ('different request', 'redirect', 'network', 'undefined', 'not a function', 'invalid', 'certificate', 'fetch', 'io context', 'asynchronous', 'error code', 'cross', 'promise', 'illegal', 'synchronous') if name in message]
                logging.getLogger('zappa.auth').warning('Clerk key retrieval failed: %s; categories=%s', type(exc).__name__, ','.join(categories))
                return Response.json({'detail': 'Authentication key service temporarily unavailable'}, status=503)
            return await asgi.fetch(worker_application, request, self.env, self.ctx)

    async def scheduled(self, controller, env=None, ctx=None):
        async with lock:
            import main
            try:
                await main.waitlist_email.process_pending(main.engine, send_waitlist_email, limit=20)
                await main.email_flows.process_pending(main.engine, send_waitlist_email, limit=10)
            except Exception:
                import logging
                logging.getLogger('zappa.waitlist_email').warning('Waitlist email queue temporarily unavailable')
            if str(getattr(controller,'cron','')) == '*/5 * * * *':
                return  # Email-only tick; do not run retention or directory sync.
            # The existing midnight retention trigger remains unchanged. A
            # separate hourly trigger reconciles registrations without running
            # customer retention more often.
            if main.RETENTION_INTERVAL_HOURS > 0 and str(getattr(controller, 'cron', '')) != '15 * * * *':
                await main.retention_once()
            await synchronize_admin_directory()
