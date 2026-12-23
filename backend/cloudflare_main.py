"""Cloudflare Python Worker adapter for the existing FastAPI application."""
import asyncio
import os
from urllib.parse import quote
from workers import WorkerEntrypoint, asgi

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
application = None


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
        global application
        # Hyperdrive's synchronous sockets must not be shared across requests.
        async with lock:
            if application is None:
                db = self.env.HYPERDRIVE
                user = quote(str(db.user), safe='')
                password = quote(str(db.password), safe='')
                database = quote(str(db.database), safe='')
                os.environ['DATABASE_URL'] = f'postgresql+pg8000://{user}:{password}@{db.host}:{db.port}/{database}'
                os.environ['Zappa_WORKER'] = '1'
                for key in ('FRONTEND_URL', 'PUBLIC_API_URL', 'GITHUB_CLIENT_ID', 'GITHUB_CLIENT_SECRET', 'GITHUB_APP_SLUG', 'GITHUB_APP_CLIENT_ID', 'GITHUB_APP_CLIENT_SECRET', 'GITHUB_APP_TOKEN_KEY', 'Zappa_PUBLIC_ORIGIN', 'COOKIE_SECURE', 'VERCEL_INTEGRATION_SLUG', 'VERCEL_INTEGRATION_CLIENT_ID', 'VERCEL_INTEGRATION_CLIENT_SECRET', 'VERCEL_TOKEN_KEY', 'CLERK_ISSUER', 'CLERK_JWKS_URL', 'CLERK_AUTHORIZED_PARTIES', 'CLERK_WEBHOOK_SECRET', 'GEO_FORWARD_SECRET', 'GEO_CF_HMAC_SECRET', 'SHARE_CARD_SECRET', 'ADMIN_CLERK_USER_IDS', 'CLERK_SECRET_KEY'):
                    value = getattr(self.env, key, None)
                    if value is not None: os.environ[key] = str(value)
                from main import app
                application = app
                app.state.worker_db_lock = lock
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
        global application
        async with lock:
            if application is None:
                db = self.env.HYPERDRIVE
                user = quote(str(db.user), safe='')
                password = quote(str(db.password), safe='')
                database = quote(str(db.database), safe='')
                os.environ['DATABASE_URL'] = f'postgresql+pg8000://{user}:{password}@{db.host}:{db.port}/{database}'
                os.environ['Zappa_WORKER'] = '1'
                for key in ('FRONTEND_URL', 'PUBLIC_API_URL', 'GITHUB_CLIENT_ID', 'GITHUB_CLIENT_SECRET', 'GITHUB_APP_SLUG', 'GITHUB_APP_CLIENT_ID', 'GITHUB_APP_CLIENT_SECRET', 'GITHUB_APP_TOKEN_KEY', 'Zappa_PUBLIC_ORIGIN', 'COOKIE_SECURE', 'VERCEL_INTEGRATION_SLUG', 'VERCEL_INTEGRATION_CLIENT_ID', 'VERCEL_INTEGRATION_CLIENT_SECRET', 'VERCEL_TOKEN_KEY', 'CLERK_ISSUER', 'CLERK_JWKS_URL', 'CLERK_AUTHORIZED_PARTIES', 'CLERK_WEBHOOK_SECRET', 'GEO_FORWARD_SECRET', 'GEO_CF_HMAC_SECRET', 'SHARE_CARD_SECRET', 'ADMIN_CLERK_USER_IDS', 'CLERK_SECRET_KEY'):
                    value = getattr(self.env, key, None)
                    if value is not None: os.environ[key] = str(value)
                from main import app
                application = app
                app.state.worker_db_lock = lock
            import main
            if main.RETENTION_INTERVAL_HOURS > 0:
                await main.retention_once()
