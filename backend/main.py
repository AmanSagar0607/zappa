"""Zappa analytics API. Configure Clerk and a PostgreSQL URL before deployment."""
import asyncio
import base64
import hashlib
import hmac
import ipaddress
import io
import json
import logging
import math
import os
import re
import secrets
import socket
import tarfile
import tempfile
import threading
import time
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from urllib.parse import urlencode, urlsplit
from uuid import uuid4

import httpx
import jwt
import maxminddb
from maxminddb.errors import InvalidDatabaseError
from jwt import PyJWKClient
from svix.webhooks import Webhook, WebhookVerificationError
from dotenv import load_dotenv
from ua_parser import parse as parse_user_agent
from pathlib import Path
from fastapi import Cookie, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool
from sqlalchemy.exc import IntegrityError
from github_install import create_install_pr, enable_tracking_pr, installation_status
from payment_adapters import StripeAdapter
import overview_reporting
import ai_traffic
from api_keys import ApiKeys
import ai_traffic_reporting
import public_sharing
import waitlist_email
import business_settings
import email_flows
import admin_identity
from admin import AdminService
from crawler_discovery import provider_profile
from favicons import fetch_project_favicon
from project_domains import normalize_project_domain
from cryptography.fernet import Fernet, InvalidToken

load_dotenv(Path(__file__).with_name('.env'))
DATABASE_URL = os.getenv('DATABASE_URL', '')
if not DATABASE_URL:
    raise RuntimeError('DATABASE_URL must be set to the existing PostgreSQL database')
if DATABASE_URL.startswith('sqlite:'):
    raise RuntimeError('SQLite is disabled; configure DATABASE_URL with the existing PostgreSQL database')
if DATABASE_URL.startswith('postgresql://'):
    DATABASE_URL = 'postgresql+psycopg://' + DATABASE_URL[len('postgresql://'):]
if os.getenv('Zappa_WORKER'):
    engine = create_engine(DATABASE_URL, connect_args={'ssl_context': False}, poolclass=NullPool)
else:
    engine = create_engine(DATABASE_URL, connect_args={'check_same_thread': False} if DATABASE_URL.startswith('sqlite') else {}, pool_pre_ping=True)
FRONTEND_URL = os.getenv('FRONTEND_URL', 'http://localhost:3000').rstrip('/')
PUBLIC_API_URL = os.getenv('PUBLIC_API_URL', 'http://localhost:3000').rstrip('/')
CLERK_ISSUER = os.getenv('CLERK_ISSUER', '').rstrip('/')
CLERK_JWKS_URL = os.getenv('CLERK_JWKS_URL', '')
CLERK_AUTHORIZED_PARTIES = tuple(x.strip() for x in os.getenv('CLERK_AUTHORIZED_PARTIES', '').split(',') if x.strip())
CLERK_WEBHOOK_SECRET = os.getenv('CLERK_WEBHOOK_SECRET', '')
SECURE = os.getenv('COOKIE_SECURE', 'false').lower() == 'true'
# Client IP is forwarded over the authenticated internal route, then resolved locally.
# The collector never trusts a proxy-supplied country code.
GEO_FORWARD_SECRET = os.getenv('GEO_FORWARD_SECRET', '')
GEO_CF_HMAC_SECRET = os.getenv('GEO_CF_HMAC_SECRET', '')
GEOIP_DATABASE_PATH = Path(os.getenv('GEOIP_DATABASE_PATH', str(Path(__file__).with_name('GeoLite2-Country.mmdb'))))
MAXMIND_ACCOUNT_ID = os.getenv('MAXMIND_ACCOUNT_ID', '')
MAXMIND_LICENSE_KEY = os.getenv('MAXMIND_LICENSE_KEY', '')
GEOIP_UPDATE_INTERVAL_DAYS = max(1, int(os.getenv('GEOIP_UPDATE_INTERVAL_DAYS', '7')))
_geoip_reader = None
_geoip_reader_path = None
_geoip_reader_mtime = None
_geoip_reader_lock = threading.Lock()
_geo_replay_cleanup_lock = threading.Lock()
_geo_replay_cleanup_at = 0
# Shared secret for POST /internal/retention. Optional: the API also runs retention on
# its own schedule, so self-hosted and single-instance deployments need no external cron.
RETENTION_SECRET = os.getenv('RETENTION_SECRET', '')
RETENTION_INTERVAL_HOURS = float(os.getenv('RETENTION_INTERVAL_HOURS', '24'))
RETENTION_START_DELAY_SECONDS = float(os.getenv('RETENTION_START_DELAY_SECONDS', '30'))
retention_log = logging.getLogger('Zappa.retention')
geoip_log = logging.getLogger('Zappa.geoip')
if not retention_log.handlers:
    _retention_handler = logging.StreamHandler()
    _retention_handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(name)s %(message)s'))
    retention_log.addHandler(_retention_handler)
retention_log.setLevel(logging.INFO)
# Drop requests whose User-Agent identifies a crawler, monitor, or automation client.
FILTER_BOTS = os.getenv('FILTER_BOTS', 'true').lower() == 'true'
BOT_USER_AGENT = re.compile(
    r'(?:bot\b|crawler|spider|crawl|slurp|scrapy|archiver|'
    r'headlesschrome|phantomjs|puppeteer|playwright|selenium|lighthouse|pagespeed|'
    r'pingdom|uptime|statuscake|gtmetrix|'
    r'facebookexternalhit|whatsapp|telegrambot|slackbot|discordbot|embedly|quora link preview|'
    r'ahrefs|semrush|mj12bot|dotbot|petalbot|bytespider|dataforseo|seznam|yandex|baidu|'
    r'googlebot|bingbot|duckduckbot|applebot|'
    r'curl/|wget/|python-requests|python-urllib|go-http-client|okhttp|libwww)',
    re.I,
)


def is_bot(user_agent: str) -> bool:
    """Return True for obvious crawlers, monitors, and non-browser clients."""
    return bool(BOT_USER_AGENT.search(user_agent or ''))


def parse_user_agent_families(value: str) -> tuple[str | None, str | None]:
    """Return coarse browser and OS names; never retain the raw user-agent string."""
    if not value:
        return None, None
    try:
        parsed = parse_user_agent(value[:2048])
    except Exception:
        return None, None

    browser = parsed.user_agent.family if parsed.user_agent else None
    if browser:
        lowered = browser.lower()
        if lowered.startswith('chrome'):
            browser = 'Chrome'
        elif lowered.startswith('edge'):
            browser = 'Edge'
        elif lowered.startswith('firefox'):
            browser = 'Firefox'
        elif lowered.startswith('safari') or lowered == 'mobile safari':
            browser = 'Safari'
        elif lowered.startswith('opera'):
            browser = 'Opera'

    operating_system = parsed.os.family if parsed.os else None
    if operating_system:
        lowered = operating_system.lower()
        if lowered.startswith(('mac os', 'macos', 'macintosh')):
            operating_system = 'macOS'
        elif lowered.startswith('windows'):
            operating_system = 'Windows'
        elif lowered.startswith('ios'):
            operating_system = 'iOS'
        elif lowered.startswith('android'):
            operating_system = 'Android'
        elif lowered.startswith(('chrome os', 'chromeos')):
            operating_system = 'Chrome OS'
        elif lowered.startswith('ubuntu'):
            operating_system = 'Ubuntu'
        elif lowered.startswith('linux'):
            operating_system = 'Linux'
    return browser, operating_system
ISO_COUNTRIES = frozenset('AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY BZ CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI VN VU WF WS YE YT ZA ZM ZW'.split())

def geoip_country(ip_value: str | None) -> str | None:
    """Resolve an IP to ISO alpha-2 using the locally installed country database."""
    try:
        address = ipaddress.ip_address((ip_value or '').strip())
    except ValueError:
        return None
    if not address.is_global:
        return None
    global _geoip_reader, _geoip_reader_path, _geoip_reader_mtime
    with _geoip_reader_lock:
        try:
            stat = GEOIP_DATABASE_PATH.stat()
        except OSError:
            return None
        database_path = str(GEOIP_DATABASE_PATH)
        if _geoip_reader is None or _geoip_reader_path != database_path or _geoip_reader_mtime != stat.st_mtime_ns:
            try:
                reader = maxminddb.open_database(database_path)
            except (OSError, InvalidDatabaseError):
                _geoip_reader = None
                _geoip_reader_path = None
                _geoip_reader_mtime = None
                return None
            previous_reader = _geoip_reader
            _geoip_reader = reader
            _geoip_reader_path = database_path
            _geoip_reader_mtime = stat.st_mtime_ns
            if previous_reader is not None:
                previous_reader.close()
        try:
            record = _geoip_reader.get(str(address))
        except (OSError, InvalidDatabaseError):
            return None
    if not record:
        return None
    country = (record.get('country') or {}).get('iso_code') or (record.get('registered_country') or {}).get('iso_code')
    return country if country in ISO_COUNTRIES else None


def update_geoip_database_if_due() -> bool:
    """Download the country database on the backend host, never per visitor lookup."""
    if not (MAXMIND_ACCOUNT_ID and MAXMIND_LICENSE_KEY):
        return False
    try:
        if GEOIP_DATABASE_PATH.is_file() and time.time() - GEOIP_DATABASE_PATH.stat().st_mtime < GEOIP_UPDATE_INTERVAL_DAYS * 86400:
            return False
        response = httpx.get(
            'https://download.maxmind.com/geoip/databases/GeoLite2-Country/download?suffix=tar.gz',
            auth=(MAXMIND_ACCOUNT_ID, MAXMIND_LICENSE_KEY),
            follow_redirects=True,
            timeout=60,
        )
        response.raise_for_status()
        with tarfile.open(fileobj=io.BytesIO(response.content), mode='r:gz') as archive:
            database = next((member for member in archive.getmembers() if member.isfile() and member.name.endswith('/GeoLite2-Country.mmdb')), None)
            if database is None:
                raise ValueError('GeoLite2 download did not contain a country database')
            source = archive.extractfile(database)
            if source is None:
                raise ValueError('GeoLite2 country database could not be read')
            GEOIP_DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=GEOIP_DATABASE_PATH.parent, suffix='.mmdb', delete=False) as temporary:
                temporary_path = Path(temporary.name)
                temporary.write(source.read())
        try:
            candidate = maxminddb.open_database(str(temporary_path))
            candidate.close()
            os.replace(temporary_path, GEOIP_DATABASE_PATH)
        finally:
            temporary_path.unlink(missing_ok=True)
        return True
    except (httpx.HTTPError, OSError, tarfile.TarError, InvalidDatabaseError, ValueError):
        geoip_log.warning('GeoIP database update failed')
        return False


GITHUB_APP_SLUG = os.getenv('GITHUB_APP_SLUG', '')
GITHUB_APP_CLIENT_ID = os.getenv('GITHUB_APP_CLIENT_ID', '')
GITHUB_APP_CLIENT_SECRET = os.getenv('GITHUB_APP_CLIENT_SECRET', '')
GITHUB_APP_TOKEN_KEY = os.getenv('GITHUB_APP_TOKEN_KEY', '')
Zappa_PUBLIC_ORIGIN = os.getenv('Zappa_PUBLIC_ORIGIN', '')
PAYMENT_ENCRYPTION_KEY = os.getenv('PAYMENT_ENCRYPTION_KEY', '')
VERCEL_INTEGRATION_SLUG = os.getenv('VERCEL_INTEGRATION_SLUG', '')
VERCEL_INTEGRATION_CLIENT_ID = os.getenv('VERCEL_INTEGRATION_CLIENT_ID', '')
VERCEL_INTEGRATION_CLIENT_SECRET = os.getenv('VERCEL_INTEGRATION_CLIENT_SECRET', '')
VERCEL_TOKEN_KEY = os.getenv('VERCEL_TOKEN_KEY', '')
app = FastAPI(title='Zappa API')

@app.get('/health')
async def health():
    """Confirm the API can reach its configured database without exposing credentials."""
    try:
        with engine.connect() as db:
            db.execute(text('SELECT 1'))
            sharing_ready = bool(db.execute(text("SELECT to_regclass('project_public_sharing') IS NOT NULL")).scalar_one())
    except Exception as exc:
        raise HTTPException(503, 'Database connection is unavailable') from exc
    return {
        'status': 'ok',
        'database': 'connected',
        'public_analytics': {
            'configured': len(os.getenv('SHARE_CARD_SECRET', '')) >= 32,
            'storage_ready': sharing_ready,
        },
        'ingestion': {
            'bot_filter': FILTER_BOTS,
            'client_ip_forwarding': bool(GEO_FORWARD_SECRET),
            'cloudflare_geo_forwarding': len(GEO_CF_HMAC_SECRET) >= 32,
            'geoip_database': GEOIP_DATABASE_PATH.is_file(),
            'geoip_auto_update': bool(MAXMIND_ACCOUNT_ID and MAXMIND_LICENSE_KEY),
        },
        'retention': {
            'scheduled_hours': RETENTION_INTERVAL_HOURS,
            'external_trigger': bool(RETENTION_SECRET),
            'last_run_at': getattr(app.state, 'retention_last_run', None),
            'last_totals': getattr(app.state, 'retention_last_totals', None),
        },
    }


@app.post('/internal/retention')
async def run_retention(request: Request):
    """Delete expired events for every project. Optional external trigger."""
    supplied = request.headers.get('x-Zappa-retention-secret', '')
    if not RETENTION_SECRET or not secrets.compare_digest(digest(supplied), digest(RETENTION_SECRET)):
        raise HTTPException(401, 'Unauthorized')
    return await retention_once()


async def retention_once():
    """Run one retention pass off the event loop."""
    # Imported lazily: expire imports this module for the engine and clock.
    from expire import enforce_retention

    if os.getenv('Zappa_WORKER'):
        totals = enforce_retention()
    else:
        totals = await asyncio.to_thread(enforce_retention)
    app.state.retention_last_run = stamp(now())
    app.state.retention_last_totals = totals
    return totals


async def retention_loop():
    await asyncio.sleep(RETENTION_START_DELAY_SECONDS)
    while True:
        try:
            await retention_once()
        except Exception:
            retention_log.exception('scheduled retention failed')
        await asyncio.sleep(RETENTION_INTERVAL_HOURS * 3600)


async def geoip_update_loop():
    while True:
        await asyncio.to_thread(update_geoip_database_if_due)
        await asyncio.sleep(86400)


async def waitlist_email_loop():
    while True:
        try:
            await waitlist_email.process_pending(engine)
            await email_flows.process_pending(engine)
        except Exception:
            logging.getLogger('zappa.waitlist_email').warning('Waitlist email queue temporarily unavailable')
        await asyncio.sleep(60)


@app.on_event('startup')
async def start_waitlist_email_scheduler():
    app.state.waitlist_email_task = asyncio.create_task(waitlist_email_loop())


@app.on_event('startup')
async def migrate_schema_when_enabled():
    if os.getenv('RUN_DB_MIGRATIONS_ON_STARTUP', '').lower() != 'true':
        return
    def migrate():
        from alembic import command
        from alembic.config import Config
        config = Config(str(Path(__file__).with_name('alembic.ini')))
        config.set_main_option('script_location', str(Path(__file__).with_name('migrations')))
        with engine.begin() as db:
            db.execute(text('SELECT pg_advisory_xact_lock(927451006)'))
            command.upgrade(config, 'head')
    await asyncio.to_thread(migrate)


@app.on_event('startup')
async def start_retention_scheduler():
    if RETENTION_INTERVAL_HOURS <= 0:
        retention_log.info('scheduled retention disabled')
        return
    app.state.retention_task = asyncio.create_task(retention_loop())


@app.on_event('startup')
async def start_geoip_updater():
    app.state.geoip_task = asyncio.create_task(geoip_update_loop())


@app.on_event('shutdown')
async def stop_retention_scheduler():
    for task_name in ('retention_task', 'geoip_task', 'waitlist_email_task'):
        task = getattr(app.state, task_name, None)
        if task:
            task.cancel()

def now(): return datetime.now(timezone.utc)
def digest(value): return hashlib.sha256(value.encode()).hexdigest()
def new_write_key(): return 'Zappa_' + secrets.token_urlsafe(24)
def new_ai_crawler_key(): return 'ZappaCrawler_' + secrets.token_urlsafe(32)
def new_verification_token(): return secrets.token_urlsafe(24)
def stamp(value): return value.isoformat()

def parse_stamp(value):
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)

def resolve_session(db, project_id, visitor_id, event_id, event_time):
    """Return an existing session id or create one after 30 minutes idle or a new UTC day."""
    if not visitor_id:
        return None
    params = {'project': project_id, 'visitor': visitor_id, 'id': event_id, 'ts': stamp(event_time)}
    neighbours = [
        db.execute(text('SELECT occurred_at, session_id FROM events WHERE project_id=:project AND visitor_id=:visitor AND id<>:id AND occurred_at<=:ts ORDER BY occurred_at DESC LIMIT 1'), params).mappings().first(),
        db.execute(text('SELECT occurred_at, session_id FROM events WHERE project_id=:project AND visitor_id=:visitor AND id<>:id AND occurred_at>=:ts ORDER BY occurred_at ASC LIMIT 1'), params).mappings().first(),
    ]
    for row in neighbours:
        if not row or not row['session_id']:
            continue
        try:
            last = parse_stamp(row['occurred_at'])
        except ValueError:
            continue
        gap = abs((event_time - last).total_seconds())
        if gap <= SESSION_IDLE_SECONDS and last.astimezone(timezone.utc).date() == event_time.astimezone(timezone.utc).date():
            return row['session_id']
    return str(uuid4())

def typed_property(value):
    """Return canonical storage columns and a type name for a property value."""
    if isinstance(value, bool):
        return ('true' if value else 'false'), None, value, 'boolean'
    return str(value), float(value), None, 'number'

def store_event_properties(db, project_id, event_id, properties, at):
    """Index each property and update the project's declared-key registry."""
    for name, value in properties.items():
        value_text, value_number, value_boolean, value_type = typed_property(value)
        db.execute(text('''
            INSERT INTO event_properties (project_id,event_id,name,value_text,value_number,value_boolean)
            VALUES (:project,:event,:name,:text,:number,:boolean)
            ON CONFLICT (project_id,event_id,name) DO NOTHING
        '''), {'project':project_id,'event':event_id,'name':name,'text':value_text,'number':value_number,'boolean':value_boolean})
        db.execute(text('''
            INSERT INTO project_property_keys (project_id,name,value_type,first_seen_at,last_seen_at)
            VALUES (:project,:name,:type,:at,:at)
            ON CONFLICT (project_id,name) DO UPDATE SET
              value_type=CASE WHEN project_property_keys.value_type=excluded.value_type THEN project_property_keys.value_type ELSE 'mixed' END,
              first_seen_at=LEAST(project_property_keys.first_seen_at,excluded.first_seen_at),
              last_seen_at=GREATEST(project_property_keys.last_seen_at,excluded.last_seen_at)
        '''), {'project':project_id,'name':name,'type':value_type,'at':at})

def property_filter(property_key, value):
    """Return a SQL fragment and params matching an indexed property, or empty when unfiltered."""
    if not property_key:
        return '', {}
    params = {'prop_name': property_key, 'prop_text': value}
    match = 'ep.value_text = :prop_text'
    try:
        params['prop_number'] = float(value)
    except (TypeError, ValueError):
        pass
    else:
        match = '(ep.value_text = :prop_text OR ep.value_number = :prop_number)'
    return f'ep.name = :prop_name AND {match}', params

RATE_WINDOW_SECONDS = 60
RATE_LIMIT_IP_PER_MINUTE = int(os.getenv('RATE_LIMIT_IP_PER_MINUTE', '120'))
RATE_LIMIT_PROJECT_PER_MINUTE = int(os.getenv('RATE_LIMIT_PROJECT_PER_MINUTE', '600'))
VERIFY_LIMIT_PER_MINUTE = int(os.getenv('VERIFY_LIMIT_PER_MINUTE', '5'))
SESSION_IDLE_MINUTES = int(os.getenv('SESSION_IDLE_MINUTES', '30'))
SESSION_IDLE_SECONDS = SESSION_IDLE_MINUTES * 60

class RateLimiter:
    """Durable fixed-window counter shared by every process using the same database."""
    def __init__(self, db_engine, clock=time.time):
        self.engine = db_engine
        self.clock = clock

    def consume(self, bucket, limit, window_seconds=RATE_WINDOW_SECONDS):
        window = int(self.clock()) // window_seconds * window_seconds
        with self.engine.begin() as db:
            hits = db.execute(text('''
                INSERT INTO rate_limits (bucket, window_start, hits) VALUES (:bucket, :window, 1)
                ON CONFLICT (bucket) DO UPDATE SET
                    hits = CASE WHEN rate_limits.window_start = :window THEN rate_limits.hits + 1 ELSE 1 END,
                    window_start = :window
                RETURNING hits
            '''), {'bucket': bucket, 'window': window}).scalar_one()
        return hits <= limit

limiter = RateLimiter(engine)
def clerk_jwks_url():
    if CLERK_JWKS_URL:
        return CLERK_JWKS_URL
    if CLERK_ISSUER.startswith('https://'):
        # Clerk's issuer host exposes the standard JWKS endpoint.
        return CLERK_ISSUER + '/.well-known/jwks.json'
    return ''

_jwks_client = None
_jwks_url_cached = None

def verify_clerk_token(token):
    """Verify a Clerk session JWT; never accept decoded, unsigned claims."""
    global _jwks_client, _jwks_url_cached
    if not CLERK_ISSUER or not CLERK_AUTHORIZED_PARTIES:
        raise HTTPException(503, 'Clerk authentication is not configured')
    url = clerk_jwks_url()
    if not url.startswith('https://'):
        raise HTTPException(503, 'Clerk JWKS is not configured securely')
    try:
        if _jwks_client is None or _jwks_url_cached != url:
            _jwks_client = PyJWKClient(url, timeout=5, cache_jwk_set=True)
            _jwks_url_cached = url
        signing_key = _jwks_client.get_signing_key_from_jwt(token)
        claims = jwt.decode(token, signing_key.key, algorithms=['RS256'], issuer=CLERK_ISSUER,
                            options={'require': ['sub', 'iss', 'exp', 'nbf', 'azp']})
        if claims.get('azp') not in CLERK_AUTHORIZED_PARTIES:
            raise jwt.InvalidTokenError('Unauthorized party')
        if not isinstance(claims.get('sub'), str) or not claims['sub']:
            raise jwt.InvalidTokenError('Missing subject')
        return claims
    except Exception:
        # JWKS/network/config failures fail closed and never reveal token or provider details.
        raise HTTPException(401, 'Invalid or unverifiable Clerk session') from None

async def session_user(request: Request, __session: str | None = Cookie(default=None)):
    authorization = request.headers.get('authorization', '')
    token = authorization[7:].strip() if authorization.lower().startswith('bearer ') else __session
    if not token:
        raise HTTPException(401, 'Sign in required')
    claims = verify_clerk_token(token)
    subject = claims['sub']
    handle = next((claims.get(k) for k in ('username', 'preferred_username', 'name') if isinstance(claims.get(k), str) and claims[k].strip()), subject)
    handle = re.sub(r'[^A-Za-z0-9_.@ -]', '', handle).strip()[:255] or subject
    with engine.begin() as db:
        db.execute(text('INSERT INTO clerk_profiles (clerk_id, display_handle) VALUES (:id,:handle) ON CONFLICT (clerk_id) DO UPDATE SET display_handle=excluded.display_handle WHERE clerk_profiles.deleted_at IS NULL'), {'id':subject,'handle':handle})
        profile = db.execute(text('SELECT clerk_id, display_handle, deleted_at FROM clerk_profiles WHERE clerk_id=:id'), {'id':subject}).mappings().first()
        if profile and profile['deleted_at'] is None:
            admin_identity.record_activity(db, subject)
    if not profile or profile['deleted_at'] is not None:
        raise HTTPException(401, 'Account is unavailable')
    return {'id': subject, 'clerk_id': subject, 'login': profile['display_handle']}

def owned(db, project_id, user_id):
    row = db.execute(text('SELECT * FROM projects WHERE id=:id AND user_id=:user'), {'id': project_id, 'user': user_id}).mappings().first()
    if not row: raise HTTPException(404, 'Project not found')
    return row

api_credentials = ApiKeys(engine, limiter)
api_credentials.install(app, session_user, owned)

admin_service = AdminService(engine, system_snapshot=lambda: {
    'retention_enabled': RETENTION_INTERVAL_HOURS > 0,
    'retention_interval_hours': RETENTION_INTERVAL_HOURS,
    'retention_last_run': getattr(app.state, 'retention_last_run', None),
    'retention_last_totals': getattr(app.state, 'retention_last_totals', None),
})
admin_service.install(app, session_user)
import launch_settings
launch_settings.install(app, engine, admin_service.require_admin)
business_settings.install(app, engine, admin_service.require_admin)
email_flows.install(app, engine, admin_service.require_admin, limiter)

async def analytics_user(request: Request):
    credential = api_credentials.optional(request, 'analytics:read', request.path_params.get('project_id'))
    if credential:
        return {'id': credential['created_by'], 'api_key_id': credential['id']}
    return await session_user(request, request.cookies.get('__session'))

@app.post('/api/clerk-webhook')
async def clerk_webhook(request: Request):
    """Verify Clerk/Svix delivery before updating the server-only account mirror."""
    if not CLERK_WEBHOOK_SECRET:
        raise HTTPException(503, 'Clerk webhook is not configured')
    body = await request.body()
    headers = {key: request.headers.get(key, '') for key in ('svix-id', 'svix-timestamp', 'svix-signature')}
    try:
        event = Webhook(CLERK_WEBHOOK_SECRET).verify(body, headers)
    except (WebhookVerificationError, ValueError, TypeError):
        raise HTTPException(400, 'Invalid Clerk webhook') from None
    try:
        with engine.begin() as db:
            admin_identity.process_webhook(db, event, headers['svix-id'], delivery_timestamp=headers['svix-timestamp'])
    except (ValueError, TypeError, KeyError):
        raise HTTPException(400, 'Invalid Clerk identity event') from None
    return {'received': True}

@app.get('/api/me')
async def me(user=Depends(session_user)): return user


class ProjectInput(BaseModel):
    name: str = Field(min_length=1,max_length=100)
    domain: str = Field(min_length=1,max_length=2048)


class ProjectFavouriteInput(BaseModel):
    is_favorite: bool

class RetentionInput(BaseModel):
    retention_days: int = Field(ge=1, le=90)

class WaitlistInput(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    consent: bool = Field(strict=True)

class GoalInput(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    event_name: str = Field(min_length=1, max_length=64)
    target_count: int = Field(gt=0, le=1000000000, strict=True)

@app.post('/api/waitlist', status_code=202)
async def join_waitlist(data: WaitlistInput):
    email = data.email.strip().lower()
    if not re.fullmatch(r'[^@\s]{1,64}@[^@\s]{1,253}\.[^@\s]{2,63}', email):
        raise HTTPException(422, 'Enter a valid email address')
    if not data.consent:
        raise HTTPException(422, 'Consent is required to join the waitlist')
    if not limiter.consume('waitlist:' + digest(email), 3, 60):
        raise HTTPException(429, 'Please wait before trying again')
    with engine.begin() as db:
        at = now()
        created = db.execute(text('INSERT INTO waitlist_signups (email,consented_at) VALUES (:email,:at) ON CONFLICT (email) DO NOTHING RETURNING email'), {'email':email, 'at':at}).scalar_one_or_none()
        if created:
            member=email_flows.ensure_member(db,email,at)
            waitlist_email.enqueue(db, email, at,manage_token=member['manage_token'])
    try:
        await waitlist_email.process_pending(engine, getattr(app.state, 'waitlist_email_send', None), email=email, limit=1)
    except Exception:
        # The signup and outbox are already committed; retry on the scheduler.
        logging.getLogger('zappa.waitlist_email').warning('Waitlist email queue temporarily unavailable')
    return {'accepted': True, 'already_registered': not bool(created)}

class GitHubInstallInput(BaseModel):
    repository: str = Field(min_length=3, max_length=200)
    path: str = Field(min_length=1, max_length=250)
    installation_id: int = Field(gt=0)
    write_key: str = Field(min_length=1, max_length=200)

class GitRepositoryInput(BaseModel):
    repository: str = Field(min_length=3, max_length=200, pattern=r'^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$')
    installation_id: int = Field(gt=0)

def app_cipher():
    if not all((GITHUB_APP_SLUG, GITHUB_APP_CLIENT_ID, GITHUB_APP_CLIENT_SECRET, GITHUB_APP_TOKEN_KEY)):
        raise HTTPException(503, 'GitHub App is not configured by the Zappa administrator')
    try: return Fernet(GITHUB_APP_TOKEN_KEY.encode())
    except ValueError: raise HTTPException(503, 'GitHub App token key is invalid')

def app_user_token(value, user):
    with engine.connect() as db:
        row = db.execute(text('SELECT encrypted_token FROM github_connections WHERE user_id=:user'), {'user': user['id']}).first()
    if row:
        try: return app_cipher().decrypt(row[0].encode()).decode()
        except (InvalidToken, ValueError, TypeError): raise HTTPException(401, 'Connect GitHub repositories again')
    try:
        data = json.loads(app_cipher().decrypt((value or '').encode(), ttl=3600))
        if data['user_id'] != user['id']: raise ValueError()
        return data['token']
    except (InvalidToken, ValueError, KeyError, TypeError):
        raise HTTPException(401, 'Connect GitHub repositories again')

async def github_app_request(token, path):
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.get('https://api.github.com'+path, headers={'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28'})
        if response.status_code != 200: raise HTTPException(403, 'GitHub access expired or was revoked; reconnect GitHub')
        return response.json()
    except httpx.RequestError as exc: raise HTTPException(503, 'Could not connect to GitHub') from exc

async def github_app_pages(token, path, key):
    """Follow numbered GitHub pages with a bounded response size."""
    items = []
    for page in range(1, 11):
        result = await github_app_request(token, f'{path}?per_page=100&page={page}')
        batch = result.get(key, [])
        items.extend(batch)
        if len(batch) < 100: return items, False
    return items, True

@app.get('/api/github-app/status')
async def github_app_status(user=Depends(session_user)):
    configured = all((GITHUB_APP_SLUG, GITHUB_APP_CLIENT_ID, GITHUB_APP_CLIENT_SECRET, GITHUB_APP_TOKEN_KEY))
    return {'configured': bool(configured), 'install_url': 'https://github.com/apps/'+GITHUB_APP_SLUG+'/installations/new' if configured else None, 'public_origin_configured': bool(Zappa_PUBLIC_ORIGIN)}

@app.get('/api/github-app/connect')
async def github_app_connect(user=Depends(session_user)):
    cipher = app_cipher()
    state = secrets.token_urlsafe(32)
    params = urlencode({'client_id':GITHUB_APP_CLIENT_ID, 'redirect_uri':PUBLIC_API_URL+'/api/github-app/callback', 'state':state})
    response = RedirectResponse('https://github.com/login/oauth/authorize?'+params, status_code=302)
    response.set_cookie('Zappa_app_state', cipher.encrypt(json.dumps({'state':state,'user_id':user['id']}).encode()).decode(), httponly=True, secure=SECURE, samesite='lax', max_age=600, path='/')
    return response

@app.get('/api/github-app/callback')
async def github_app_callback(code: str, state: str, Zappa_app_state: str | None = Cookie(default=None), user=Depends(session_user)):
    cipher = app_cipher()
    try:
        data = json.loads(cipher.decrypt((Zappa_app_state or '').encode(), ttl=600))
        if data['user_id'] != user['id'] or not secrets.compare_digest(data['state'], state): raise ValueError()
    except (InvalidToken, ValueError, KeyError, TypeError): raise HTTPException(400, 'Invalid or expired GitHub connection request')
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            result = await client.post('https://github.com/login/oauth/access_token', data={'client_id':GITHUB_APP_CLIENT_ID,'client_secret':GITHUB_APP_CLIENT_SECRET,'code':code,'redirect_uri':PUBLIC_API_URL+'/api/github-app/callback'}, headers={'Accept':'application/json'})
        token = result.json().get('access_token')
        if not token: raise HTTPException(400, 'GitHub connection failed; try again')
        profile = await github_app_request(token, '/user')
        # GitHub repository authorization is independent from Zappa account identity. Project ownership was checked above.
    except httpx.RequestError as exc: raise HTTPException(503, 'Could not connect to GitHub') from exc
    with engine.begin() as db:
        db.execute(text('INSERT INTO github_connections (user_id,encrypted_token) VALUES (:user,:token) ON CONFLICT (user_id) DO UPDATE SET encrypted_token=:token'), {'user':user['id'], 'token':cipher.encrypt(token.encode()).decode()})
    installations, _ = await github_app_pages(token, '/user/installations', 'installations')
    installed = any(item.get('app_slug', '').lower() == GITHUB_APP_SLUG.lower() for item in installations)
    destination = FRONTEND_URL+'/dashboard' if installed else 'https://github.com/apps/'+GITHUB_APP_SLUG+'/installations/new'
    response = RedirectResponse(destination, status_code=302)
    response.delete_cookie('Zappa_app_token', path='/')
    response.delete_cookie('Zappa_app_state', path='/')
    return response

@app.get('/api/github-app/repositories')
async def github_app_repositories(Zappa_app_token: str | None = Cookie(default=None), user=Depends(session_user)):
    token = app_user_token(Zappa_app_token, user)
    installations, truncated = await github_app_pages(token, '/user/installations', 'installations')
    repos = []
    for installation in installations:
        if installation.get('app_slug', '').lower() != GITHUB_APP_SLUG.lower(): continue
        result, repo_truncated = await github_app_pages(token, f"/user/installations/{int(installation['id'])}/repositories", 'repositories')
        truncated = truncated or repo_truncated
        repos.extend({'full_name':r['full_name'],'installation_id':installation['id']} for r in result)
    return {'repositories': repos, 'installation_count': sum(1 for item in installations if item.get('app_slug', '').lower() == GITHUB_APP_SLUG.lower()), 'available_app_slugs': [item.get('app_slug') for item in installations if item.get('app_slug')], 'truncated': truncated}

@app.get('/api/projects/{project_id}/github-install/status')
async def github_install_status(project_id: str, response: Response, Zappa_app_token: str | None = Cookie(default=None), user=Depends(session_user)):
    response.headers['Cache-Control'] = 'no-store'
    with engine.connect() as db:
        owned(db, project_id, user['id'])
        repo = db.execute(text('SELECT full_name, installation_id FROM project_repositories WHERE project_id=:id'), {'id':project_id}).mappings().first()
        event_count = db.execute(text('SELECT COUNT(*) FROM events WHERE project_id=:id'), {'id':project_id}).scalar_one()
        latest_event = db.execute(text('SELECT MAX(occurred_at) FROM events WHERE project_id=:id'), {'id':project_id}).scalar_one()
    if not repo: raise HTTPException(404, 'Connect a repository first')
    token = app_user_token(Zappa_app_token, user)
    installations, _ = await github_app_pages(token, '/user/installations', 'installations')
    if not any(int(i['id']) == repo['installation_id'] and i.get('app_slug', '').lower() == GITHUB_APP_SLUG.lower() for i in installations):
        raise HTTPException(403, 'The GitHub App no longer has access to this repository. Check the installation.')
    repositories, _ = await github_app_pages(token, f"/user/installations/{repo['installation_id']}/repositories", 'repositories')
    if not any(r['full_name'].lower() == repo['full_name'].lower() for r in repositories): raise HTTPException(403, 'The GitHub App no longer has access to this repository.')
    result = await installation_status(token, repo['full_name'], project_id)
    result['analytics'] = {'event_count': event_count, 'latest_event': latest_event}
    return result

@app.post('/api/projects/{project_id}/github-install')
async def github_install(project_id: str, data: GitHubInstallInput, Zappa_app_token: str | None = Cookie(default=None), user=Depends(session_user)):
    with engine.connect() as db: owned(db, project_id, user['id'])
    token = app_user_token(Zappa_app_token, user)
    result, _ = await github_app_pages(token, f'/user/installations/{data.installation_id}/repositories', 'repositories')
    if not any(repo['full_name'].lower() == data.repository.lower() for repo in result): raise HTTPException(403, 'Repository is not accessible to this account')
    return await create_install_pr(token, data.repository, data.path, project_id, Zappa_PUBLIC_ORIGIN, data.write_key)

@app.post('/api/projects/{project_id}/github-install/enable-tracking')
async def enable_github_tracking(project_id: str, Zappa_app_token: str | None = Cookie(default=None), user=Depends(session_user)):
    with engine.connect() as db:
        owned(db, project_id, user['id'])
        repo = db.execute(text('SELECT full_name FROM project_repositories WHERE project_id=:id'), {'id':project_id}).mappings().first()
    if not repo: raise HTTPException(404, 'Connect a repository first')
    token = app_user_token(Zappa_app_token, user)
    return await enable_tracking_pr(token, repo['full_name'], project_id)

@app.get('/api/projects/{project_id}/git')
async def get_project_git(project_id: str, user=Depends(session_user)):
    with engine.connect() as db:
        owned(db, project_id, user['id'])
        row = db.execute(text('SELECT full_name, installation_id FROM project_repositories WHERE project_id=:id'), {'id': project_id}).mappings().first()
        return {'repository': dict(row) if row else None}

@app.put('/api/projects/{project_id}/git')
async def connect_project_git(project_id: str, data: GitRepositoryInput, Zappa_app_token: str | None = Cookie(default=None), user=Depends(session_user)):
    with engine.connect() as db: owned(db, project_id, user['id'])
    token = app_user_token(Zappa_app_token, user)
    installations, _ = await github_app_pages(token, '/user/installations', 'installations')
    if not any(int(item['id']) == data.installation_id and item.get('app_slug', '').lower() == GITHUB_APP_SLUG.lower() for item in installations):
        raise HTTPException(403, 'This GitHub App installation is not accessible to this account')
    repositories, _ = await github_app_pages(token, f'/user/installations/{data.installation_id}/repositories', 'repositories')
    selected = next((item for item in repositories if item['full_name'].lower() == data.repository.lower()), None)
    if selected is None: raise HTTPException(403, 'Repository is not accessible to this account')
    with engine.begin() as db:
        owned(db, project_id, user['id'])
        db.execute(text('INSERT INTO project_repositories (project_id,full_name,installation_id) VALUES (:id,:name,:installation) ON CONFLICT (project_id) DO UPDATE SET full_name=:name, installation_id=:installation'), {'id':project_id,'name':selected['full_name'],'installation':data.installation_id})
    return {'repository': {'full_name':selected['full_name'], 'installation_id':data.installation_id}}

@app.delete('/api/projects/{project_id}/git')
async def disconnect_project_git(project_id: str, user=Depends(session_user)):
    with engine.begin() as db:
        owned(db, project_id, user['id'])
        db.execute(text('DELETE FROM project_repositories WHERE project_id=:id'), {'id':project_id})
    return {'repository': None}

@app.get('/api/projects')
async def projects(user=Depends(session_user)):
    since = stamp(now() - timedelta(days=7))
    with engine.connect() as db:
        rows = db.execute(text('''SELECT p.id, p.name, p.domain, p.retention_days, p.favicon_data, p.favicon_checked_at, p.is_favorite,
            (p.write_key_hash IS NOT NULL) AS has_write_key,
            (p.verified_at IS NOT NULL) AS verified,
            (SELECT COUNT(DISTINCT e.visitor_id) FROM events e WHERE e.project_id=p.id AND e.occurred_at>=:since) AS visitors_7d,
            (SELECT COUNT(*) FROM events e WHERE e.project_id=p.id AND e.occurred_at>=:since) AS events_7d,
            (SELECT MAX(e.occurred_at) FROM events e WHERE e.project_id=p.id) AS last_event_at
            FROM projects p WHERE p.user_id=:user ORDER BY p.name'''), {'user':user['id'], 'since':since}).mappings()
        result = [dict(r) for r in rows]
    stale = [row for row in result if row['favicon_checked_at'] is None or row['favicon_checked_at'] < now() - timedelta(hours=24)]
    semaphore = asyncio.Semaphore(4)
    async def refresh_icon(row):
        async with semaphore:
            icon = await fetch_project_favicon(row['domain'])
            with engine.begin() as db:
                db.execute(text('UPDATE projects SET favicon_data=COALESCE(:icon,favicon_data), favicon_checked_at=:checked WHERE id=:id AND user_id=:user'), {'icon':icon, 'checked':now(), 'id':row['id'], 'user':user['id']})
            if icon:
                row['favicon_data'] = icon
    await asyncio.gather(*(refresh_icon(row) for row in stale))
    for row in result:
        row.pop('favicon_checked_at', None)
    return result


@app.post('/api/projects', status_code=201)
async def create_project(data: ProjectInput, user=Depends(session_user)):
    try:
        domain = normalize_project_domain(data.domain)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    if not data.name.strip(): raise HTTPException(422, 'Project name is required')
    result = {'id':str(uuid4()),'name':data.name.strip(),'domain':domain,'retention_days':90}
    write_key = new_write_key()
    verification_token = new_verification_token()
    with engine.begin() as db: db.execute(text('INSERT INTO projects (id,user_id,name,domain,retention_days,write_key_hash,verification_token) VALUES (:id,:user,:name,:domain,90,:key_hash,:verification_token)'), {**result,'user':user['id'],'key_hash':digest(write_key),'verification_token':verification_token})
    return {**result, 'write_key': write_key, 'verification_token': verification_token, 'verified': False}


class ProjectRenameInput(BaseModel):
    name: str = Field(min_length=1, max_length=100)


@app.patch('/api/projects/{project_id}/name')
async def rename_project(project_id: str, data: ProjectRenameInput, user=Depends(session_user)):
    name = data.name.strip()
    if not name:
        raise HTTPException(422, 'Project name is required')
    with engine.begin() as db:
        owned(db, project_id, user['id'])
        db.execute(text('UPDATE projects SET name=:name WHERE id=:id AND user_id=:user'),
                   {'name': name, 'id': project_id, 'user': user['id']})
    return {'name': name}


@app.patch('/api/projects/{project_id}/favourite')
async def update_project_favourite(project_id: str, data: ProjectFavouriteInput, user=Depends(session_user)):
    with engine.begin() as db:
        owned(db, project_id, user['id'])
        db.execute(text('UPDATE projects SET is_favorite=:favorite WHERE id=:id AND user_id=:user'),
                   {'favorite':data.is_favorite, 'id':project_id, 'user':user['id']})
    return {'is_favorite':data.is_favorite}

@app.post('/api/projects/{project_id}/write-key', status_code=201)
async def rotate_write_key(project_id: str, user=Depends(session_user)):
    write_key = new_write_key()
    with engine.begin() as db:
        owned(db, project_id, user['id'])
        db.execute(text('UPDATE projects SET write_key_hash=:key_hash WHERE id=:id'), {'key_hash':digest(write_key),'id':project_id})
    return {'write_key': write_key}

@app.post('/api/projects/{project_id}/ai-crawler-key', status_code=201)
async def rotate_ai_crawler_key(project_id: str, user=Depends(session_user)):
    key = new_ai_crawler_key()
    with engine.begin() as db:
        owned(db, project_id, user['id'])
        db.execute(text('UPDATE projects SET ai_crawler_key_hash=:hash WHERE id=:id'), {'hash':digest(key),'id':project_id})
    return {'crawler_key': key}

def verification_record(token): return 'Zappa-site-verification=' + token

async def dns_has_token(domain, token):
    # Accept current Zappa challenges plus exact pre-rebrand Crease records.
    expected_by_name = {
        f'_Zappa-verification.{domain}': {verification_record(token)},
        f'_crease-verification.{domain}': {'crease-site-verification=' + token},
        domain: {verification_record(token), 'crease-site-verification=' + token},
    }
    try:
        async with httpx.AsyncClient(timeout=6) as client:
            for name, expected_values in expected_by_name.items():
                response = await client.get('https://cloudflare-dns.com/dns-query', params={'name':name,'type':'TXT'}, headers={'Accept':'application/dns-json'})
                if response.status_code != 200:
                    continue
                for answer in response.json().get('Answer', []):
                    if answer.get('type') != 16:
                        continue
                    # DNS JSON represents each TXT segment as a quoted string.
                    segments = re.findall(r'"([^"\\]*(?:\\.[^"\\]*)*)"', str(answer.get('data', '')))
                    if segments and ''.join(segments) in expected_values:
                        return True
    except (httpx.RequestError, ValueError, AttributeError, TypeError):
        return False
    return False

@app.get('/api/projects/{project_id}/verification')
async def get_verification(project_id: str, user=Depends(session_user)):
    with engine.connect() as db:
        row = owned(db, project_id, user['id'])
    return {'token':row['verification_token'],'verified':bool(row['verified_at']),'verified_at':row['verified_at'],'record':verification_record(row['verification_token']),'dns_name':f'_Zappa-verification.{row["domain"]}'}

@app.post('/api/projects/{project_id}/verification/check')
async def check_verification(project_id: str, user=Depends(session_user)):
    with engine.connect() as db:
        row = owned(db, project_id, user['id'])
    if not limiter.consume('verify-user:' + digest(user['id']), VERIFY_LIMIT_PER_MINUTE) or not limiter.consume('verify-project:' + digest(project_id), VERIFY_LIMIT_PER_MINUTE):
        raise HTTPException(429, 'Too many verification checks', headers={'Retry-After': str(RATE_WINDOW_SECONDS)})
    token, domain = row['verification_token'], row['domain']
    method = 'dns' if await dns_has_token(domain, token) else None
    checked_at = stamp(now())
    if method:
        with engine.begin() as db:
            owned(db, project_id, user['id'])
            db.execute(text('UPDATE projects SET verified_at=COALESCE(verified_at,:checked_at) WHERE id=:id'), {'checked_at':checked_at,'id':project_id})
    return {'verified':bool(row['verified_at'] or method),'method':method,'checked_at':checked_at}

@app.delete('/api/projects/{project_id}')
async def delete_project(project_id: str, user=Depends(session_user)):
    with engine.begin() as db:
        owned(db, project_id, user['id'])
        db.execute(text('DELETE FROM project_repositories WHERE project_id=:id'), {'id':project_id})
        db.execute(text('DELETE FROM project_vercel WHERE project_id=:id'), {'id':project_id})
        db.execute(text('DELETE FROM event_properties WHERE project_id=:id'), {'id':project_id})
        db.execute(text('DELETE FROM project_property_keys WHERE project_id=:id'), {'id':project_id})
        db.execute(text('DELETE FROM events WHERE project_id=:id'), {'id':project_id})
        db.execute(text('DELETE FROM analytics_sessions WHERE project_id=:id'), {'id':project_id})
        db.execute(text('DELETE FROM projects WHERE id=:id'), {'id':project_id})
    return {'ok':True}

@app.patch('/api/projects/{project_id}/retention')
async def retention(project_id: str, data: RetentionInput, user=Depends(session_user)):
    with engine.begin() as db:
        owned(db, project_id, user['id'])
        db.execute(text('UPDATE projects SET retention_days=:days WHERE id=:id'), {'days':data.retention_days,'id':project_id})
    return {'retention_days':data.retention_days}

# Campaign values deliberately exclude URL fragments and common personal identifiers.
class Attribution(BaseModel):
    utm_source: str | None = Field(default=None, pattern=r'^[a-zA-Z0-9][a-zA-Z0-9 _.-]{0,127}$')
    utm_medium: str | None = Field(default=None, pattern=r'^[a-zA-Z0-9][a-zA-Z0-9 _.-]{0,127}$')
    utm_campaign: str | None = Field(default=None, pattern=r'^[a-zA-Z0-9][a-zA-Z0-9 _.-]{0,127}$')
    utm_content: str | None = Field(default=None, pattern=r'^[a-zA-Z0-9][a-zA-Z0-9 _.-]{0,127}$')
    utm_term: str | None = Field(default=None, pattern=r'^[a-zA-Z0-9][a-zA-Z0-9 _.-]{0,127}$')

    class Config:
        extra = 'forbid'

class Event(BaseModel):
    id: str = Field(min_length=1,max_length=64)
    name: str = Field(pattern=r'^[a-zA-Z][a-zA-Z0-9_.-]{0,63}$')
    timestamp: datetime
    path: str = Field(min_length=1,max_length=512)
    visitorId: str | None = Field(default=None,max_length=64)
    sessionId: str | None = Field(default=None,max_length=64)
    properties: dict = Field(default_factory=dict)
    referrer: str | None = Field(default=None,max_length=253)
    attribution: Attribution | None = None

class Batch(BaseModel):
    projectId: str = Field(max_length=36)
    events: list[Event] = Field(min_length=1,max_length=20)

@app.post('/api/ai-crawlers', status_code=202)
async def ingest_ai_crawlers(request: Request):
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(400, 'Invalid JSON')
    if not isinstance(payload, dict) or not isinstance(payload.get('requests'), list) or len(payload['requests']) > 20:
        raise HTTPException(422, 'Expected up to 20 crawler requests')
    project_id = payload.get('projectId')
    key = request.headers.get('x-zappa-crawler-key', '')
    if not isinstance(project_id, str) or not isinstance(key, str) or len(key) > 128:
        raise HTTPException(401, 'Invalid credentials')
    api_access = api_credentials.optional(request, 'crawlers:write', project_id)
    with engine.begin() as db:
        project = db.execute(text('SELECT domain,ai_crawler_key_hash FROM projects WHERE id=:id'), {'id':project_id}).mappings().first()
        if not project or (not api_access and (not project['ai_crawler_key_hash'] or not secrets.compare_digest(digest(key), project['ai_crawler_key_hash']))):
            raise HTTPException(401, 'Invalid credentials')
        accepted = 0
        for item in payload['requests']:
            if not isinstance(item, dict): continue
            ua = item.get('userAgent', '')
            found = ai_traffic.classify_crawler(ua)
            if not found: continue
            host = item.get('hostname', '')
            path = item.get('path', '')
            method = item.get('method', '')
            request_id = item.get('requestId', '')
            try:
                dt = datetime.fromisoformat((item.get('requestedAt') or item.get('timestamp') or '').replace('Z', '+00:00'))
                raw_status = item.get('statusCode')
                status = int(raw_status) if raw_status is not None else 0
            except (ValueError, TypeError, AttributeError): continue
            if dt.tzinfo is None or abs((now()-dt.astimezone(timezone.utc)).total_seconds()) > 86400: continue
            if not isinstance(host, str) or host.lower().rstrip('.') not in {project['domain'], 'www.'+project['domain']}: continue
            if not isinstance(path, str) or not re.fullmatch(r'/[^?#\s]{0,510}', path) or '..' in path: continue
            if method not in ('GET','HEAD','POST','PUT','DELETE','OPTIONS','PATCH') or not isinstance(request_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,64}',request_id): continue
            if status != 0 and (status < 100 or status > 599): continue
            inserted = db.execute(text('''INSERT INTO ai_crawler_requests (project_id,request_id,requested_at,crawler_name,organization,category,hostname,path,method,status_code,user_agent,detection_method,verification_status) VALUES (:project,:request_id,:at,:crawler,:organization,:category,:host,:path,:method,:status,:ua,:detection_method,:verification_status) ON CONFLICT (project_id,request_id) DO NOTHING'''), {'project':project_id,'request_id':request_id,'at':dt.astimezone(timezone.utc),'crawler':found['crawler_name'],'organization':found['organization'],'category':found['category'],'host':host.lower().rstrip('.'),'path':path,'method':method,'status':status,'ua':ua[:1024] if isinstance(ua,str) else '',**{k:found[k] for k in ('detection_method','verification_status')}})
            accepted += inserted.rowcount
    return {'accepted':accepted}


@app.middleware('http')
async def limits(request: Request, call_next):
    origin = request.headers.get('origin')
    payment_webhook = bool(re.fullmatch(r'/api/payment-webhooks/stripe/[0-9a-f-]{36}', request.url.path))
    clerk_webhook_request = request.url.path == '/api/clerk-webhook'
    if request.url.path == '/api/events' and request.method == 'OPTIONS':
        return Response(status_code=204, headers={'Access-Control-Allow-Origin': origin or 'null', 'Access-Control-Allow-Methods': 'POST, OPTIONS', 'Access-Control-Allow-Headers': 'Content-Type, X-Zappa-Key', 'Vary': 'Origin'})
    waitlist_origin = origin == 'https://waitlist.zappa.in' and request.url.path in ('/api/waitlist', '/api/support')
    if request.method in ('POST', 'PUT', 'PATCH', 'DELETE') and request.url.path not in ('/api/events', '/api/ai-crawlers', '/internal/events', '/internal/events/geo', '/internal/retention', '/api/clerk-webhook', '/api/waitlist/unsubscribe', '/api/email/webhook') and not payment_webhook and not waitlist_origin and origin != FRONTEND_URL:
        return Response(status_code=403)
    if request.url.path.startswith('/api/projects/') and request.url.path.endswith('/api-keys') and request.method == 'POST':
        peer = request.client.host if request.client else 'unknown'
        if not limiter.consume('api-key-create-peer:' + digest(peer), 30): return Response(status_code=429)
    if request.url.path == '/api/ai-crawlers' and request.method == 'POST':
        peer = request.client.host if request.client else 'unknown'
        if not limiter.consume('ai-crawler-peer:' + peer, RATE_LIMIT_IP_PER_MINUTE): return Response(status_code=429)
        length = request.headers.get('content-length')
        if length and (not length.isdigit() or int(length) > 16384): return Response(status_code=413)
        body = await request.body()
        if len(body) > 16384: return Response(status_code=413)
    if payment_webhook or clerk_webhook_request:
        peer = request.client.host if request.client else 'unknown'
        if not limiter.consume('webhook-ip:' + peer, RATE_LIMIT_PROJECT_PER_MINUTE):
            return Response(status_code=429, headers={'Retry-After': str(RATE_WINDOW_SECONDS)})
        length = request.headers.get('content-length')
        if length and (not length.isdigit() or int(length) > 262144): return Response(status_code=413)
        chunks, size = [], 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > 262144: return Response(status_code=413)
            chunks.append(chunk)
        request._body = b''.join(chunks)
    if request.url.path in ('/api/events', '/internal/events', '/internal/events/geo'):
        if request.url.path == '/internal/events':
            peer = request.client.host if request.client else 'unknown'
            if not limiter.consume('forward-peer:' + peer, RATE_LIMIT_PROJECT_PER_MINUTE):
                return Response(status_code=429, headers={'Retry-After': str(RATE_WINDOW_SECONDS)})
            supplied_secret = request.headers.get('x-Zappa-forward-secret', '')
            if not GEO_FORWARD_SECRET or not secrets.compare_digest(digest(supplied_secret), digest(GEO_FORWARD_SECRET)):
                return Response(status_code=401)
        elif request.url.path == '/internal/events/geo' and len(GEO_CF_HMAC_SECRET) < 32:
            return Response(status_code=503)
        length = request.headers.get('content-length')
        if length and (not length.isdigit() or int(length)>32768): return Response(status_code=413)
        chunks, size = [], 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > 32768: return Response(status_code=413)
            chunks.append(chunk)
        body = b''.join(chunks)
        # Keep the bounded body available to FastAPI's request parser.
        request._body = body
        try:
            parsed = json.loads(body)
            project_id = parsed.get('projectId') if isinstance(parsed, dict) else None
        except (ValueError, UnicodeDecodeError):
            project_id = None
        client_key = request.client.host if request.client else 'unknown'
        if request.url.path == '/internal/events':
            forwarded_ip = request.headers.get('x-Zappa-client-ip', '')
            try:
                client_key = str(ipaddress.ip_address(forwarded_ip))
            except ValueError:
                client_key = 'proxy-unknown'
        if request.url.path != '/internal/events/geo' and not limiter.consume('ip:' + client_key, RATE_LIMIT_IP_PER_MINUTE):
            return Response(status_code=429, headers={'Retry-After': str(RATE_WINDOW_SECONDS)})
        if isinstance(project_id, str) and 0 < len(project_id) <= 36 and not limiter.consume('project:' + project_id, RATE_LIMIT_PROJECT_PER_MINUTE):
            return Response(status_code=429, headers={'Retry-After': str(RATE_WINDOW_SECONDS)})
    response = await call_next(request)
    if request.url.path.startswith('/api/'):
        response.headers['Cache-Control'] = 'no-store'
    if request.url.path == '/api/events' and origin:
        response.headers['Access-Control-Allow-Origin'] = origin
        response.headers['Vary'] = 'Origin'
    return response

def normalized_geo_envelope(request: Request, data: Batch) -> dict | None:
    if request.url.path != '/internal/events/geo':
        return None
    timestamp = request.headers.get('x-zappa-geo-timestamp', '')
    nonce = request.headers.get('x-zappa-geo-nonce', '')
    envelope = request.headers.get('x-zappa-geo-envelope', '')
    supplied = request.headers.get('x-zappa-geo-signature', '')
    if len(GEO_CF_HMAC_SECRET) < 32 or not re.fullmatch(r'\d{10}', timestamp) or not re.fullmatch(r'[0-9a-f-]{36}', nonce, re.I) or not re.fullmatch(r'[A-Za-z0-9_-]{1,2048}', envelope) or not re.fullmatch(r'[0-9a-f]{64}', supplied):
        raise HTTPException(401, 'Invalid geolocation forwarding signature')
    issued_at = int(timestamp)
    if abs(int(time.time()) - issued_at) > 300:
        raise HTTPException(401, 'Expired geolocation forwarding request')
    try:
        raw = base64.urlsafe_b64decode(envelope + '=' * (-len(envelope) % 4))
        geo = json.loads(raw.decode('utf-8'))
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
        raise HTTPException(401, 'Invalid geolocation forwarding envelope')
    if not isinstance(geo, dict) or geo.get('geo_source') != 'cloudflare':
        raise HTTPException(401, 'Invalid geolocation forwarding envelope')
    body = request._body if hasattr(request, '_body') else b''
    payload_hash = hashlib.sha256(body).hexdigest()
    canonical = f'zappa-geo-v1\n{timestamp}\n{nonce}\n{data.projectId}\n{payload_hash}\n{envelope}'.encode()
    expected = hmac.new(GEO_CF_HMAC_SECRET.encode(), canonical, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, supplied):
        raise HTTPException(401, 'Invalid geolocation forwarding signature')
    country = str(geo.get('country') or '').upper()
    continent = str(geo.get('continent_code') or '').upper()
    latitude, longitude = geo.get('latitude'), geo.get('longitude')
    def clean(value, max_length):
        return value.strip()[:max_length] if isinstance(value, str) and value.strip() else None
    def coordinate(value, limit):
        try:
            number = float(value)
            return round(number, 2) if math.isfinite(number) and abs(number) <= limit else None
        except (TypeError, ValueError):
            return None
    normalized_country = country if country in ISO_COUNTRIES else None
    return {
        'country': normalized_country,
        'country_name': clean(geo.get('country_name'), 96) if normalized_country else None,
        'region_code': clean(geo.get('region_code'), 32).upper() if clean(geo.get('region_code'), 32) else None,
        'region_name': clean(geo.get('region_name'), 128),
        'city_name': clean(geo.get('city_name'), 128),
        'continent_code': continent if continent in {'AF','AN','AS','EU','NA','OC','SA'} else None,
        'timezone': clean(geo.get('timezone'), 64),
        'latitude': coordinate(latitude, 90),
        'longitude': coordinate(longitude, 180),
        'postal_code': clean(geo.get('postal_code'), 24),
        'geo_source': 'cloudflare',
        'nonce': nonce,
        'issued_at': issued_at,
    }


def geo_replay_cleanup_due() -> bool:
    global _geo_replay_cleanup_at
    current = int(time.time())
    with _geo_replay_cleanup_lock:
        if current - _geo_replay_cleanup_at < 60:
            return False
        _geo_replay_cleanup_at = current
        return True


@app.post('/api/events')
@app.post('/internal/events')
@app.post('/internal/events/geo')
async def ingest(data: Batch, request: Request):
    client_ip = request.client.host if request.client else None
    if request.url.path == '/internal/events':
        client_ip = request.headers.get('x-Zappa-client-ip')
    geo = normalized_geo_envelope(request, data)
    country = geo['country'] if geo else geoip_country(client_ip)
    origin = request.headers.get('origin', '')
    api_access = api_credentials.optional(request, 'events:write', data.projectId)
    with engine.begin() as db:
        if geo:
            if geo_replay_cleanup_due():
                db.execute(text('DELETE FROM geo_forward_replays WHERE issued_at < :cutoff'), {'cutoff': int(time.time()) - 600})
            try:
                db.execute(text('INSERT INTO geo_forward_replays (nonce,issued_at) VALUES (:nonce,:issued_at)'), {'nonce':geo['nonce'],'issued_at':geo['issued_at']})
            except IntegrityError:
                raise HTTPException(401, 'Geolocation forwarding request was already used')
        project = db.execute(text('SELECT domain, write_key_hash, verified_at FROM projects WHERE id=:id'), {'id':data.projectId}).mappings().first()
        if not project: raise HTTPException(404, 'Project not found')
        supplied = request.headers.get('x-Zappa-key', '')
        if not supplied and request.headers.get('authorization', '').lower().startswith('bearer '):
            supplied = request.headers['authorization'][7:].strip()
        if not api_access and (not project['write_key_hash'] or not supplied or not secrets.compare_digest(digest(supplied), project['write_key_hash'])):
            raise HTTPException(401, 'Invalid project write key')
        if not project['verified_at']:
            raise HTTPException(403, 'Project domain is not verified')
        host = urlsplit(origin).hostname if origin else None
        domain = project['domain']
        alternate = domain[4:] if domain.startswith('www.') else 'www.' + domain
        if host not in (domain, alternate): raise HTTPException(403, 'Origin does not match project')
        user_agent = request.headers.get('user-agent', '')
        if FILTER_BOTS and is_bot(user_agent):
            # Accepted by the protocol but deliberately not stored, so crawlers and
            # uptime monitors never inflate visitor or session counts.
            return {'accepted': 0, 'filtered': 'bot'}
        browser, operating_system = parse_user_agent_families(user_agent)
        inserted = 0
        for e in data.events:
            if not e.path.startswith('/') or '?' in e.path or '#' in e.path: raise HTTPException(422, 'Invalid path')
            if len(e.properties)>20 or any(not re.fullmatch(r'[a-zA-Z][a-zA-Z0-9_.-]{0,63}', k) or re.search(r'password|token|secret|email', k, re.I) or not isinstance(v, (int, float, bool)) or (isinstance(v, float) and not math.isfinite(v)) for k,v in e.properties.items()): raise HTTPException(422, 'Invalid event properties')
            t = e.timestamp if e.timestamp.tzinfo else e.timestamp.replace(tzinfo=timezone.utc)
            event_time = t.astimezone(timezone.utc)
            if abs((now()-event_time).total_seconds()) > 86400 * 7: raise HTTPException(422, 'Event timestamp out of range')
            ua = user_agent.lower(); device = 'mobile' if 'mobile' in ua else 'desktop' if ua else 'unknown'
            referrer = e.referrer.lower() if e.referrer and re.fullmatch(r'[a-zA-Z0-9.-]+', e.referrer) else None
            session_id = resolve_session(db, data.projectId, e.visitorId, e.id, event_time)
            result=db.execute(text('''INSERT INTO events (project_id,id,name,occurred_at,path,visitor_id,session_id,country,device,browser,operating_system,referrer,properties,country_name,region_code,region_name,city_name,continent_code,timezone,latitude,longitude,postal_code,geo_source)
                VALUES (:project,:id,:name,:ts,:path,:visitor,:session,:country,:device,:browser,:operating_system,:referrer,:properties,:country_name,:region_code,:region_name,:city_name,:continent_code,:timezone,:latitude,:longitude,:postal_code,:geo_source)
                ON CONFLICT (project_id,id) DO NOTHING'''), {'project':data.projectId,'id':e.id,'name':e.name,'ts':stamp(event_time),'path':e.path,'visitor':e.visitorId,'session':session_id,'country':country,'device':device,'browser':browser,'operating_system':operating_system,'referrer':referrer,'properties':json.dumps(e.properties), **({key:geo[key] for key in ('country_name','region_code','region_name','city_name','continent_code','timezone','latitude','longitude','postal_code','geo_source')} if geo else {key:None for key in ('country_name','region_code','region_name','city_name','continent_code','timezone','latitude','longitude','postal_code','geo_source')})})
            inserted += result.rowcount
            if result.rowcount and e.name == 'pageview' and e.visitorId and session_id:
                external_referrer = referrer if referrer not in (domain, alternate) else None
                campaign = e.attribution.model_dump() if e.attribution else {}
                db.execute(text('''
                    INSERT INTO attribution_touchpoints
                      (project_id,event_id,visitor_id,session_id,occurred_at,landing_page,referrer_domain,
                       utm_source,utm_medium,utm_campaign,utm_content,utm_term)
                    VALUES (:project,:event,:visitor,:session,:at,:path,:referrer,
                            :utm_source,:utm_medium,:utm_campaign,:utm_content,:utm_term)
                '''), {'project':data.projectId,'event':e.id,'visitor':e.visitorId,
                       'session':session_id,'at':event_time,'path':e.path,'referrer':external_referrer,
                       **{key:campaign.get(key) for key in ('utm_source','utm_medium','utm_campaign','utm_content','utm_term')}})
            if result.rowcount and e.properties:
                store_event_properties(db, data.projectId, e.id, e.properties, stamp(event_time))
            if result.rowcount and session_id:
                db.execute(text('''
                    INSERT INTO analytics_sessions (project_id,session_id,visitor_id,started_at,last_activity_at,entry_page,exit_page,pageview_count)
                    VALUES (:project,:session,:visitor,:at,:at,:path,:path,:pageview)
                    ON CONFLICT (project_id,session_id) DO UPDATE SET
                      visitor_id=COALESCE(analytics_sessions.visitor_id,excluded.visitor_id),
                      entry_page=CASE WHEN excluded.started_at < analytics_sessions.started_at THEN excluded.entry_page ELSE analytics_sessions.entry_page END,
                      started_at=CASE WHEN excluded.started_at < analytics_sessions.started_at THEN excluded.started_at ELSE analytics_sessions.started_at END,
                      exit_page=CASE WHEN excluded.last_activity_at >= analytics_sessions.last_activity_at THEN excluded.exit_page ELSE analytics_sessions.exit_page END,
                      last_activity_at=CASE WHEN excluded.last_activity_at > analytics_sessions.last_activity_at THEN excluded.last_activity_at ELSE analytics_sessions.last_activity_at END,
                      pageview_count=analytics_sessions.pageview_count+excluded.pageview_count
                '''), {'project':data.projectId,'session':session_id,'visitor':e.visitorId,'at':stamp(event_time),'path':e.path,'pageview':1 if e.name == 'pageview' else 0})
    return {'accepted': inserted}

def payment_cipher():
    if not PAYMENT_ENCRYPTION_KEY:
        raise HTTPException(503, 'Payment integration encryption is not configured')
    try:
        return Fernet(PAYMENT_ENCRYPTION_KEY.encode())
    except (ValueError, TypeError) as exc:
        raise HTTPException(503, 'Payment integration encryption is invalid') from exc


class StripeConnection(BaseModel):
    signing_secret: str = Field(min_length=16, max_length=255, pattern=r'^whsec_[A-Za-z0-9]+$')
    live_mode: bool


@app.post('/api/projects/{project_id}/payment-integrations/stripe', status_code=201)
async def connect_stripe(project_id: str, data: StripeConnection, user=Depends(session_user)):
    cipher = payment_cipher()
    integration_id = str(uuid4())
    with engine.begin() as db:
        owned(db, project_id, user['id'])
        exists = db.execute(text("SELECT 1 FROM payment_integrations WHERE project_id=:project AND provider='stripe'"), {'project':project_id}).first()
        if exists: raise HTTPException(409, 'Disconnect the existing Stripe integration first')
        try:
            db.execute(text("INSERT INTO payment_integrations (id,project_id,provider,live_mode,encrypted_signing_secret,created_at) VALUES (:id,:project,'stripe',:live,:secret,:at)"), {'id':integration_id,'project':project_id,'live':data.live_mode,'secret':cipher.encrypt(data.signing_secret.encode()).decode(),'at':now()})
        except IntegrityError as exc:
            raise HTTPException(409, 'Stripe integration already exists') from exc
    return {'id':integration_id,'provider':'stripe','live_mode':data.live_mode,'status':'awaiting_webhook','webhook_url':PUBLIC_API_URL + '/api/payment-webhooks/stripe/' + integration_id}


@app.get('/api/projects/{project_id}/payment-integrations/stripe')
async def stripe_status(project_id: str, user=Depends(session_user)):
    with engine.connect() as db:
        owned(db, project_id, user['id'])
        row = db.execute(text("SELECT id,live_mode,last_verified_event_at FROM payment_integrations WHERE project_id=:project AND provider='stripe'"), {'project':project_id}).mappings().first()
    if not row: return {'connected':False}
    return {'connected':True,'live_mode':row['live_mode'],'status':'receiving' if row['last_verified_event_at'] else 'awaiting_webhook','last_verified_event_at':row['last_verified_event_at'],'webhook_url':PUBLIC_API_URL + '/api/payment-webhooks/stripe/' + row['id']}


@app.delete('/api/projects/{project_id}/payment-integrations/stripe')
async def disconnect_stripe(project_id: str, user=Depends(session_user)):
    with engine.begin() as db:
        owned(db, project_id, user['id'])
        db.execute(text("DELETE FROM payment_integrations WHERE project_id=:project AND provider='stripe'"), {'project':project_id})
    return {'connected':False}


@app.post('/api/payment-webhooks/stripe/{integration_id}')
async def stripe_webhook(integration_id: str, request: Request):
    with engine.begin() as db:
        row = db.execute(text("SELECT i.*, p.retention_days FROM payment_integrations i JOIN projects p ON p.id=i.project_id WHERE i.id=:id AND i.provider='stripe' FOR UPDATE OF i"), {'id':integration_id}).mappings().first()
        if not row: raise HTTPException(404, 'Integration not found')
        try:
            secret = payment_cipher().decrypt(row['encrypted_signing_secret'].encode()).decode()
            event = StripeAdapter().verify(await request.body(), request.headers.get('stripe-signature', ''), secret)
        except (InvalidToken, UnicodeDecodeError) as exc:
            raise HTTPException(503, 'Integration credentials are unavailable') from exc
        except ValueError as exc:
            raise HTTPException(400, 'Invalid Stripe webhook') from exc
        if event.live_mode != row['live_mode']: raise HTTPException(400, 'Webhook mode does not match integration')
        inserted = db.execute(text('''INSERT INTO payment_webhook_events (integration_id,provider_event_id,event_type,received_at)
            VALUES (:integration,:event,:type,:at) ON CONFLICT DO NOTHING RETURNING provider_event_id'''), {'integration':integration_id,'event':event.event_id,'type':event.event_type,'at':now()}).first()
        if not inserted: return {'received':True,'duplicate':True}
        if event.payment and event.payment.occurred_at >= now() - timedelta(days=row['retention_days']):
            payment = event.payment
            result = db.execute(text('''INSERT INTO payments
                (project_id,provider,live_mode,provider_transaction_id,provider_customer_id,amount_minor,refunded_minor,currency,occurred_at)
                VALUES (:project,'stripe',:live,:transaction,:customer,:amount,:refunded,:currency,:occurred)
                ON CONFLICT (project_id,provider,live_mode,provider_transaction_id) DO UPDATE SET
                  refunded_minor=GREATEST(payments.refunded_minor,excluded.refunded_minor),
                  provider_customer_id=COALESCE(payments.provider_customer_id,excluded.provider_customer_id)
                WHERE payments.currency=excluded.currency AND payments.amount_minor=excluded.amount_minor
                RETURNING provider_transaction_id'''), {'project':row['project_id'],'live':event.live_mode,'transaction':payment.transaction_id,'customer':payment.customer_id,'amount':payment.amount_minor,'refunded':payment.refunded_minor,'currency':payment.currency,'occurred':payment.occurred_at}).first()
            if not result: raise HTTPException(409, 'Conflicting payment data requires reconciliation')
        db.execute(text('UPDATE payment_integrations SET last_verified_event_at=:at WHERE id=:id'), {'at':now(),'id':integration_id})
    return {'received':True,'duplicate':False}


def report_window(days, start_date, end_date):
    if (start_date is None) != (end_date is None): raise HTTPException(422, 'Provide both start and end dates')
    if start_date is None:
        end = now()
        return end - timedelta(days=days-1), end + timedelta(microseconds=1), days
    if end_date < start_date or (end_date-start_date).days >= 90 or end_date > now().date():
        raise HTTPException(422, 'Date range must cover 1 to 90 days and end no later than today')
    start = datetime.combine(start_date, datetime.min.time(), timezone.utc)
    end = datetime.combine(end_date + timedelta(days=1), datetime.min.time(), timezone.utc)
    return start, end, (end_date-start_date).days + 1


@app.get('/api/projects/{project_id}/summary')
async def summary(project_id: str, days: int = 30, start: date | None = None, end: date | None = None, property: str | None = Query(default=None, max_length=64), value: str | None = Query(default=None, max_length=256), timezone_name: str = Query(default='UTC', alias='timezone'), compact: bool = False, user=Depends(session_user)):
    if days not in (7,30,90): raise HTTPException(422, 'Unsupported date range')
    if (property is None) != (value is None): raise HTTPException(422, 'property and value must be provided together')
    if timezone_name not in ('UTC', 'Asia/Kolkata'):
        raise HTTPException(422, 'Unsupported reporting timezone')
    if timezone_name == 'Asia/Kolkata':
        if start is None or end is None:
            raise HTTPException(422, 'Provide both start and end dates for Asia/Kolkata')
        local_zone = ZoneInfo('Asia/Kolkata')
        if end < start or (end - start).days >= 90 or end > now().astimezone(local_zone).date():
            raise HTTPException(422, 'Date range must cover 1 to 90 days and end no later than today')
        first_day, last_day = start, end
        days = (end - start).days + 1
        start = datetime.combine(start, datetime.min.time(), local_zone).astimezone(timezone.utc)
        end = datetime.combine(end + timedelta(days=1), datetime.min.time(), local_zone).astimezone(timezone.utc)
    else:
        start, end, days = report_window(days, start, end)
        first_day, last_day = start.date(), (end - timedelta(microseconds=1)).date()
    previous_start = start - timedelta(days=days)
    params={'id':project_id,'since':stamp(start),'until':stamp(end)}
    previous_params={'id':project_id,'since':stamp(previous_start),'until':stamp(start)}
    with engine.connect() as db:
        owned(db, project_id, user['id'])
        source = 'events'
        if property is not None:
            known = db.execute(text('SELECT 1 FROM project_property_keys WHERE project_id=:id AND name=:name'), {'id':project_id,'name':property}).first()
            if not known: raise HTTPException(422, 'Unknown property key')
            clause, extra = property_filter(property, value)
            params.update(extra)
            previous_params.update(extra)
            source = f'(SELECT e.* FROM events e JOIN event_properties ep ON ep.project_id=e.project_id AND ep.event_id=e.id WHERE {clause}) AS events'
        if compact:
            # Project cards only need totals and their sparkline, not the full
            # report's previous window, sessions and eight breakdown queries.
            day_expression = "to_char(CAST(occurred_at AS timestamptz) AT TIME ZONE 'Asia/Kolkata', 'YYYY-MM-DD')" if timezone_name == 'Asia/Kolkata' else 'substr(occurred_at,1,10)'
            rows = db.execute(text(f'''SELECT {day_expression} AS day,
                COUNT(*) AS events, COUNT(DISTINCT visitor_id) AS visitors
                FROM {source} WHERE project_id=:id AND occurred_at>=:since AND occurred_at<:until
                GROUP BY {day_expression} ORDER BY day'''), params).mappings().all()
            total = db.execute(text(f'''SELECT COUNT(*) AS events,COUNT(DISTINCT visitor_id) AS visitors
                FROM {source} WHERE project_id=:id AND occurred_at>=:since AND occurred_at<:until'''), params).mappings().one()
            last_event_at = db.execute(text('SELECT MAX(occurred_at) FROM events WHERE project_id=:id'), {'id':project_id}).scalar()
            daily = {row['day']: row for row in rows}
            series = []
            day = first_day
            while day <= last_day:
                row = daily.get(day.isoformat(), {})
                series.append({'date': day.isoformat(), 'events': int(row.get('events') or 0), 'visitors': int(row.get('visitors') or 0)})
                day += timedelta(days=1)
            return {'metrics': {'events': int(total['events']), 'visitors': int(total['visitors'])},
                    'series': series, 'last_event_at': last_event_at, 'days': days}
        def metric_window(query_params, until=False):
            clause = ' AND occurred_at<:until' if until else ''
            row = db.execute(text(f"SELECT COUNT(*) AS events, SUM(CASE WHEN name='pageview' THEN 1 ELSE 0 END) AS pageviews, COUNT(DISTINCT visitor_id) AS visitors FROM {source} WHERE project_id=:id AND occurred_at>=:since{clause}"), query_params).mappings().one()
            row = dict(row)
            if property is not None:
                row['sessions'] = db.execute(text(f'SELECT COUNT(DISTINCT session_id) FROM {source} WHERE project_id=:id AND occurred_at>=:since{clause}'), query_params).scalar_one()
            else:
                session_clause = ' AND started_at<:until' if until else ''
                row['sessions'] = db.execute(text(f'SELECT COUNT(*) FROM analytics_sessions WHERE project_id=:id AND started_at>=:since{session_clause}'), query_params).scalar_one()
            return {k:(v or 0) for k,v in row.items()}
        metrics=metric_window(params, until=True)
        previous=metric_window(previous_params, until=True)
        if property is not None:
            session_rows=db.execute(text(f'SELECT MIN(occurred_at) AS started_at, MAX(occurred_at) AS last_activity_at FROM {source} WHERE project_id=:id AND occurred_at>=:since AND occurred_at<:until AND session_id IS NOT NULL GROUP BY session_id'), params).mappings().all()
        else:
            session_rows=db.execute(text('SELECT started_at,last_activity_at FROM analytics_sessions WHERE project_id=:id AND started_at>=:since AND started_at<:until'), params).mappings().all()
        durations=[]
        for row in session_rows:
            try:
                elapsed=(datetime.fromisoformat(row['last_activity_at'])-datetime.fromisoformat(row['started_at'])).total_seconds()
                if elapsed >= 0: durations.append(elapsed)
            except (TypeError, ValueError):
                continue
        last_event_at=db.execute(text('SELECT MAX(occurred_at) FROM events WHERE project_id=:id'), {'id':project_id}).scalar()
        day_expression = "to_char(CAST(occurred_at AS timestamptz) AT TIME ZONE 'Asia/Kolkata', 'YYYY-MM-DD')" if timezone_name == 'Asia/Kolkata' else 'substr(occurred_at,1,10)'
        daily=db.execute(text(f"SELECT {day_expression} AS day, COUNT(*) AS events, SUM(CASE WHEN name='pageview' THEN 1 ELSE 0 END) AS pageviews, COUNT(DISTINCT visitor_id) AS visitors, COUNT(DISTINCT session_id) AS sessions FROM {source} WHERE project_id=:id AND occurred_at>=:since AND occurred_at<:until GROUP BY {day_expression} ORDER BY day"), params).mappings()
        daily_rows={row['day']:row for row in daily}
        series=[]
        day=first_day
        while day<=last_day:
            row=daily_rows.get(day.isoformat())
            series.append({'date':day.isoformat(),'events':int((row or {}).get('events') or 0),'pageviews':int((row or {}).get('pageviews') or 0),'visitors':int((row or {}).get('visitors') or 0),'sessions':int((row or {}).get('sessions') or 0)})
            day += timedelta(days=1)
        def breakdown(column):
            return [dict(r) for r in db.execute(text(f'SELECT COALESCE({column}, :unknown) AS label, COUNT(*) AS count FROM {source} WHERE project_id=:id AND occurred_at>=:since AND occurred_at<:until AND name=:name GROUP BY {column} ORDER BY count DESC LIMIT 10'), {**params,'unknown':'Unknown','name':'pageview'}).mappings()]
        country_visitors=[dict(r) for r in db.execute(text(f"SELECT COALESCE(country, :unknown) AS label, COUNT(DISTINCT visitor_id) AS count FROM {source} WHERE project_id=:id AND occurred_at>=:since AND occurred_at<:until AND name=:name AND visitor_id IS NOT NULL GROUP BY country ORDER BY count DESC LIMIT 10"), {**params,'unknown':'Unknown','name':'pageview'}).mappings()]
        event_names=[dict(r) for r in db.execute(text('SELECT name AS label, COUNT(*) AS count FROM events WHERE project_id=:id AND occurred_at>=:since AND occurred_at<:until GROUP BY name ORDER BY count DESC LIMIT 20'), params).mappings()]
        return {'metrics':metrics,'previous':previous,'series':series,'last_event_at':last_event_at,'pages':breakdown('path'),'devices':breakdown('device'),'browsers':breakdown('browser'),'operating_systems':breakdown('operating_system'),'countries':breakdown('country'),'country_visitors':country_visitors,'referrers':breakdown('referrer'),'event_names':event_names,'days':days,'filter':{'property':property,'value':value},'average_session_duration_seconds':round(sum(durations)/len(durations)) if durations else 0}


public_sharing.PublicSharing(engine, limiter).install(app, session_user, owned)


@app.get('/api/projects/{project_id}/geography')
async def geography(
    project_id: str,
    level: str = 'country',
    days: int = 30,
    start: date | None = None,
    end: date | None = None,
    timezone_name: str = Query(default='UTC', alias='timezone', min_length=1, max_length=64),
    country: str | None = Query(default=None, min_length=2, max_length=2),
    region_code: str | None = Query(default=None, max_length=32),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=50),
    user=Depends(session_user),
):
    if level not in ('country', 'region', 'city'):
        raise HTTPException(422, 'Unsupported geography level')
    if level == 'city' and (not country or not region_code):
        raise HTTPException(422, 'Choose a country and region before viewing cities')
    if country and country.upper() not in ISO_COUNTRIES:
        raise HTTPException(422, 'Invalid country code')
    try:
        report_timezone = ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError):
        raise HTTPException(422, 'Invalid timezone')
    if (start is None) != (end is None):
        raise HTTPException(422, 'start and end must be provided together')
    if start is None:
        if days not in (7, 30, 90):
            raise HTTPException(422, 'Unsupported date range')
        end = datetime.now(report_timezone).date()
        start = end - timedelta(days=days - 1)
    if end < start or (end - start).days >= 90 or end > datetime.now(report_timezone).date():
        raise HTTPException(422, 'Date range must cover 1 to 90 days and end no later than today in the selected timezone')
    start_at = datetime.combine(start, datetime.min.time(), report_timezone).astimezone(timezone.utc)
    end_at = datetime.combine(end + timedelta(days=1), datetime.min.time(), report_timezone).astimezone(timezone.utc)
    days = (end - start).days + 1
    params = {'id': project_id, 'since': stamp(start_at), 'until': stamp(end_at)}
    filters = ''
    if country:
        filters += ' AND country=:country'
        params['country'] = country.upper()
    if region_code:
        filters += ' AND region_code=:region_code'
        params['region_code'] = region_code.strip().upper()
    if level == 'country':
        label = "COALESCE(country_name,country,'Unknown')"
        key = "COALESCE(country,'')"
        group = 'country,country_name'
    elif level == 'region':
        label = "COALESCE(region_name,region_code,'Unknown region')"
        key = "COALESCE(country,'') || ':' || COALESCE(region_code,'')"
        group = 'country,region_code,region_name'
    else:
        label = "COALESCE(city_name,'Unknown city')"
        key = "COALESCE(country,'') || ':' || COALESCE(region_code,'') || ':' || COALESCE(city_name,'')"
        group = 'country,region_code,city_name'
    with engine.connect() as db:
        owned(db, project_id, user['id'])
        total_visitors = int(db.execute(text('SELECT COUNT(DISTINCT visitor_id) FROM events WHERE project_id=:id AND occurred_at>=:since AND occurred_at<:until AND visitor_id IS NOT NULL'), params).scalar_one() or 0)
        goals = [row[0] for row in db.execute(text('SELECT DISTINCT event_name FROM project_goals WHERE project_id=:id ORDER BY event_name LIMIT 50'), {'id':project_id}).all()]
        query_params = {**params, 'limit':page_size, 'offset':(page - 1) * page_size}
        if goals:
            goal_keys = []
            for index, goal in enumerate(goals):
                key_name = f'goal_{index}'
                goal_keys.append(':' + key_name)
                query_params[key_name] = goal
            conversions = f"COUNT(DISTINCT CASE WHEN name IN ({','.join(goal_keys)}) THEN session_id END)"
            configured = True
        else:
            conversions = 'NULL'
            configured = False
        rows = db.execute(text(f'''
            SELECT {label} AS label,{key} AS key,MAX(country) AS country_code,MAX(region_code) AS region_code,
                   AVG(latitude) AS latitude,AVG(longitude) AS longitude,COUNT(DISTINCT visitor_id) AS visitors,
                   COUNT(DISTINCT session_id) AS sessions,
                   SUM(CASE WHEN name='pageview' THEN 1 ELSE 0 END) AS pageviews,
                   {conversions} AS conversions
            FROM events
            WHERE project_id=:id AND occurred_at>=:since AND occurred_at<:until {filters}
            GROUP BY {group}
            ORDER BY visitors DESC,label ASC
            LIMIT :limit OFFSET :offset
        '''), query_params).mappings().all()
        count_row = db.execute(text(f'''SELECT COUNT(*) FROM (
            SELECT 1 FROM events WHERE project_id=:id AND occurred_at>=:since AND occurred_at<:until {filters}
            GROUP BY {group}
        ) AS location_groups'''), params).scalar_one()
    results = []
    for row in rows:
        results.append({
            'key': row['key'], 'label': row['label'],
            'country_code': row.get('country_code'), 'region_code': row.get('region_code'),
            'latitude': float(row['latitude']) if row.get('latitude') is not None else None,
            'longitude': float(row['longitude']) if row.get('longitude') is not None else None,
            'visitors': int(row['visitors'] or 0), 'sessions': int(row['sessions'] or 0),
            'pageviews': int(row['pageviews'] or 0),
            'conversions': int(row['conversions']) if row['conversions'] is not None else None,
            'verified_revenue': None,
            'share': round((int(row['visitors'] or 0) / total_visitors) * 100, 1) if total_visitors else 0,
        })
    return {
        'level': level, 'start': start.isoformat(), 'end': end.isoformat(), 'timezone': timezone_name,
        'total_visitors': total_visitors, 'conversion_configured': configured,
        'verified_revenue_available': False, 'page': page, 'page_size': page_size,
        'total_rows': int(count_row), 'rows': results,
    }

@app.get('/api/projects/{project_id}/crawler-provider')
async def crawler_provider(project_id: str, name: str = Query(min_length=1, max_length=64), user=Depends(session_user)):
    if not limiter.consume('crawler-provider:' + user['id'], 120):
        raise HTTPException(429, 'Too many icon lookups')
    with engine.connect() as db:
        owned(db, project_id, user['id'])
        row = db.execute(text(ai_traffic.crawler_read_sql('''SELECT user_agent,organization FROM ai_crawler_requests
            WHERE project_id=:project AND crawler_name=:name ORDER BY requested_at DESC LIMIT 1''')),
            {'project': project_id, 'name': name}).mappings().first()
    if not row:
        raise HTTPException(404, 'Crawler has not been observed in this project')
    return await provider_profile(project_id, name, row['organization'], row['user_agent'])


@app.get('/api/projects/{project_id}/ai-crawlers')
async def ai_crawler_details(project_id: str, start: date, end: date,
                             page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100),
                             q: str | None = Query(default=None, max_length=256),
                             crawler: str | None = Query(default=None, max_length=64),
                             category: str | None = Query(default=None, max_length=64),
                             verification: str | None = Query(default=None, pattern='^(all|verified|failed|unverified)$'),
                             method: str | None = Query(default=None, pattern='^(GET|HEAD|POST|PUT|PATCH|DELETE|OPTIONS)$'),
                             status: int | None = Query(default=None, ge=0, le=599),
                             order: str = Query(default='newest', pattern='^(newest|oldest)$'),
                             user=Depends(analytics_user)):
    if end < start or (end-start).days >= 90: raise HTTPException(422, 'Date range must cover 1 to 90 days')
    if end > now().date(): raise HTTPException(422, 'End date cannot be in the future')
    if status is not None and 0 < status < 100: raise HTTPException(422, 'Status must be 0 or an HTTP status code')
    with engine.connect() as db:
        owned(db, project_id, user['id'])
        return ai_traffic_reporting.crawler_details(db, project_id, start, end, page, page_size,
                                                   q, crawler, category, verification, method, status, order)


@app.get('/api/projects/{project_id}/overview')
async def overview(project_id: str, start: date, end: date, model: str = 'first_touch', conversion_event: str | None = Query(default=None, min_length=1, max_length=64), user=Depends(analytics_user)):
    if end < start or (end - start).days >= 90: raise HTTPException(422, 'Date range must cover 1 to 90 days')
    if end > now().date(): raise HTTPException(422, 'End date cannot be in the future')
    if model not in overview_reporting.MODELS: raise HTTPException(422, 'Unsupported attribution model')
    with engine.connect() as db:
        owned(db, project_id, user['id'])
        report = overview_reporting.report(db, project_id, start, end, model, conversion_event)
        configured = bool(db.execute(text('SELECT ai_crawler_key_hash IS NOT NULL FROM projects WHERE id=:id'), {'id':project_id}).scalar())
        report['ai_traffic'] = ai_traffic_reporting.report(db, project_id, start, end, model, conversion_event, configured)
        return report


@app.get('/api/projects/{project_id}/acquisition')
async def acquisition(project_id: str, days: int = 30, model: str = 'first_touch', user=Depends(session_user)):
    """Count active visitors by observed source; no payment or identity inference."""
    if days not in (7, 30, 90): raise HTTPException(422, 'Unsupported date range')
    if model not in ('first_touch', 'last_touch', 'last_non_direct'): raise HTTPException(422, 'Unsupported attribution model')
    end = now()
    start = end - timedelta(days=days)
    rank = {'first_touch':'first_rank', 'last_touch':'last_rank', 'last_non_direct':'non_direct_rank'}[model]
    query = f"""
        WITH visitors AS (
          SELECT DISTINCT visitor_id FROM attribution_touchpoints
          WHERE project_id=:project AND occurred_at>=:start AND occurred_at<:end
        ), classified AS (
          SELECT t.visitor_id, t.event_id, t.occurred_at,
            CASE WHEN t.utm_source IS NOT NULL OR t.utm_medium IS NOT NULL OR t.utm_campaign IS NOT NULL
                       OR t.utm_content IS NOT NULL OR t.utm_term IS NOT NULL THEN 'campaign'
                 WHEN t.referrer_domain IS NOT NULL THEN 'referral' ELSE 'direct_or_unknown' END AS source_type,
            CASE WHEN t.utm_source IS NOT NULL THEN t.utm_source
                 WHEN t.referrer_domain IS NOT NULL THEN t.referrer_domain
                 WHEN t.utm_medium IS NOT NULL OR t.utm_campaign IS NOT NULL OR t.utm_content IS NOT NULL OR t.utm_term IS NOT NULL THEN 'Unknown source'
                 ELSE 'Direct or unknown' END AS source
          FROM attribution_touchpoints t JOIN visitors v ON v.visitor_id=t.visitor_id
          WHERE t.project_id=:project AND t.occurred_at<:end
        ), ranked AS (
          SELECT *,
            ROW_NUMBER() OVER (PARTITION BY visitor_id ORDER BY occurred_at ASC,event_id ASC) AS first_rank,
            ROW_NUMBER() OVER (PARTITION BY visitor_id ORDER BY occurred_at DESC,event_id DESC) AS last_rank,
            ROW_NUMBER() OVER (PARTITION BY visitor_id ORDER BY CASE WHEN source_type='direct_or_unknown' THEN 1 ELSE 0 END,occurred_at DESC,event_id DESC) AS non_direct_rank
          FROM classified
        ), grouped AS (
          SELECT source_type,source,COUNT(*) AS visitors FROM ranked WHERE {rank}=1 GROUP BY source_type,source
        )
        SELECT source_type,source,visitors,SUM(visitors) OVER () AS total_visitors
        FROM grouped ORDER BY visitors DESC,source_type,source LIMIT 50
    """
    with engine.connect() as db:
        owned(db, project_id, user['id'])
        rows = db.execute(text(query), {'project':project_id, 'start':start, 'end':end}).mappings().all()
    return {'model':model,'days':days,'start':stamp(start),'end':stamp(end),
            'total_visitors':int(rows[0]['total_visitors']) if rows else 0,
            'sources':[{'type':r['source_type'],'source':r['source'],'visitors':r['visitors']} for r in rows]}


@app.get('/api/projects/{project_id}/properties')
async def properties(project_id: str, user=Depends(session_user)):
    with engine.connect() as db:
        owned(db, project_id, user['id'])
        rows = db.execute(text('''
            SELECT k.name, k.value_type, k.first_seen_at, k.last_seen_at,
                   COUNT(ep.event_id) AS event_count,
                   COUNT(DISTINCT ep.value_text) AS distinct_values
            FROM project_property_keys k
            LEFT JOIN event_properties ep ON ep.project_id=k.project_id AND ep.name=k.name
            WHERE k.project_id=:id
            GROUP BY k.name, k.value_type, k.first_seen_at, k.last_seen_at
            ORDER BY k.name
        '''), {'id':project_id}).mappings().all()
        value_rows = db.execute(text('''
            SELECT name, value_text, COUNT(*) AS count
            FROM event_properties WHERE project_id=:id
            GROUP BY name, value_text ORDER BY name, count DESC
        '''), {'id':project_id}).mappings().all()
    values = {}
    for row in value_rows:
        values.setdefault(row['name'], []).append({'value':row['value_text'],'count':int(row['count'])})
    return [{**dict(row), 'event_count':int(row['event_count']), 'distinct_values':int(row['distinct_values']), 'values':values.get(row['name'], [])[:20]} for row in rows]

@app.get('/api/projects/{project_id}/events')
async def project_events(project_id: str, days: int = 30, start: date | None = None, end: date | None = None, event: str | None = Query(default=None, max_length=64), path: str | None = Query(default=None, max_length=512), property: str | None = Query(default=None, max_length=64), value: str | None = Query(default=None, max_length=256), limit: int = 100, user=Depends(session_user)):
    if days not in (7,30,90): raise HTTPException(422, 'Unsupported date range')
    if not 1 <= limit <= 200: raise HTTPException(422, 'Limit must be between 1 and 200')
    if (property is None) != (value is None): raise HTTPException(422, 'property and value must be provided together')
    start, end, days = report_window(days, start, end)
    params = {'id':project_id, 'since':stamp(start), 'until':stamp(end), 'limit':limit}
    with engine.connect() as db:
        owned(db, project_id, user['id'])
        source = 'events e'
        where = ['e.project_id=:id', 'e.occurred_at>=:since', 'e.occurred_at<:until']
        if property is not None:
            known = db.execute(text('SELECT 1 FROM project_property_keys WHERE project_id=:id AND name=:name'), {'id':project_id,'name':property}).first()
            if not known: raise HTTPException(422, 'Unknown property key')
            clause, extra = property_filter(property, value)
            params.update(extra)
            source = 'events e JOIN event_properties ep ON ep.project_id=e.project_id AND ep.event_id=e.id'
            where.append(clause)
        if event is not None:
            where.append('e.name=:event'); params['event'] = event
        if path is not None:
            where.append('e.path=:path'); params['path'] = path
        rows = db.execute(text(f"SELECT e.id, e.name, e.occurred_at, e.path, e.visitor_id, e.session_id, e.country, e.device, e.referrer, e.properties FROM {source} WHERE " + ' AND '.join(where) + ' ORDER BY e.occurred_at DESC LIMIT :limit'), params).mappings().all()
    return [{'id':row['id'],'name':row['name'],'occurred_at':row['occurred_at'],'path':row['path'],'visitor_id':row['visitor_id'],'session_id':row['session_id'],'country':row['country'],'device':row['device'],'referrer':row['referrer'],'properties':json.loads(row['properties'])} for row in rows]


@app.get('/api/events/stream')
async def live_event_stream(request: Request, projectId: str = Query(min_length=1, max_length=36), after: int | None = Query(default=None, ge=0), user=Depends(session_user)):
    """Stream newly ingested events for one owned project using a durable DB cursor."""
    header_cursor = request.headers.get('last-event-id')
    if after is None and header_cursor:
        try:
            after = int(header_cursor)
        except ValueError:
            raise HTTPException(400, 'Invalid Last-Event-ID cursor') from None
        if after < 0:
            raise HTTPException(400, 'Invalid Last-Event-ID cursor')

    with engine.connect() as db:
        owned(db, projectId, user['id'])
        latest = int(db.execute(text('SELECT COALESCE(MAX(ingest_seq),0) FROM events WHERE project_id=:id'), {'id':projectId}).scalar_one())
    if after is not None and after > latest:
        raise HTTPException(400, 'Live event cursor is ahead of this project')
    cursor = latest if after is None else after

    async def stream():
        stream_cursor = cursor
        started = time.monotonic()
        last_heartbeat = started
        yield f'event: ready\nid: {stream_cursor}\ndata: {json.dumps({"cursor": stream_cursor})}\n\n'
        while time.monotonic() - started < (45 if os.getenv('Zappa_WORKER') else 3000):
            if await request.is_disconnected():
                break
            # Ten-second live updates avoid 43,200 DB polls/day per open tab.
            # Event ingestion and durable cursor replay are unchanged.
            await asyncio.sleep(10)
            if await request.is_disconnected():
                break
            try:
                if os.getenv('Zappa_WORKER'):
                    async with app.state.worker_db_lock:
                        rows = _read_live_events(projectId, stream_cursor)
                else:
                    rows = await asyncio.to_thread(_read_live_events, projectId, stream_cursor)
            except Exception:
                logging.getLogger('Zappa.live').exception('Live event poll failed')
                yield 'event: stream-error\ndata: {"retry":true}\n\n'
                break
            for row in rows:
                stream_cursor = int(row['ingest_seq'])
                payload = {
                    'id': row['id'], 'name': row['name'], 'occurred_at': row['occurred_at'],
                    'path': row['path'], 'country': row['country'], 'device': row['device'],
                    'ingest_seq': stream_cursor,
                }
                yield f'id: {stream_cursor}\nevent: analytics-event\ndata: {json.dumps(payload, separators=(",", ":"))}\n\n'
            current = time.monotonic()
            if current - last_heartbeat >= 15:
                yield ': keep-alive\n\n'
                last_heartbeat = current

    return StreamingResponse(stream(), media_type='text/event-stream', headers={
        'Cache-Control': 'no-cache, no-transform',
        'Connection': 'keep-alive',
        'X-Accel-Buffering': 'no',
    })


def _read_live_events(project_id: str, cursor: int):
    with engine.connect() as db:
        return db.execute(text('''
            SELECT ingest_seq,id,name,occurred_at,path,country,device
            FROM events WHERE project_id=:id AND ingest_seq>:cursor
            ORDER BY ingest_seq ASC LIMIT 100
        '''), {'id':project_id, 'cursor':cursor}).mappings().all()

@app.get('/api/projects/{project_id}/funnel')
async def funnel(project_id: str, first: str = Query(min_length=1, max_length=64), second: str = Query(min_length=1, max_length=64), days: int = 30, start: date | None = None, end: date | None = None, user=Depends(session_user)):
    if days not in (7,30,90): raise HTTPException(422, 'Unsupported date range')
    start, end, days = report_window(days, start, end)
    params = {'id':project_id, 'since':stamp(start), 'until':stamp(end), 'first':first, 'second':second}
    with engine.connect() as db:
        owned(db, project_id, user['id'])
        row = db.execute(text('''
            WITH first_step AS (
                SELECT session_id, MIN(occurred_at) AS at
                FROM events
                WHERE project_id=:id AND name=:first AND occurred_at>=:since AND occurred_at<:until AND session_id IS NOT NULL
                GROUP BY session_id
            ), second_step AS (
                SELECT DISTINCT f.session_id
                FROM first_step f
                JOIN events e ON e.project_id=:id AND e.session_id=f.session_id
                    AND e.name=:second AND e.occurred_at>=f.at AND e.occurred_at>=:since AND e.occurred_at<:until
            )
            SELECT (SELECT COUNT(*) FROM first_step) AS first_count,
                   (SELECT COUNT(*) FROM second_step) AS second_count
        '''), params).mappings().one()
    first_count = int(row['first_count'] or 0)
    second_count = int(row['second_count'] or 0)
    return {'first':first,'second':second,'first_count':first_count,'second_count':second_count,'conversion':round(second_count/first_count, 4) if first_count else 0,'days':days}


@app.get('/api/projects/{project_id}/funnel/multi')
async def multi_funnel(project_id: str, steps: list[str] = Query(min_length=2, max_length=5), days: int = 30, start: date | None = None, end: date | None = None, user=Depends(session_user)):
    if days not in (7,30,90): raise HTTPException(422, 'Unsupported date range')
    if any(not step.strip() or len(step) > 64 for step in steps): raise HTTPException(422, 'Each funnel event must contain 1 to 64 characters')
    start_at, end_at, days = report_window(days, start, end)
    params = {'id':project_id, 'since':stamp(start_at), 'until':stamp(end_at)}
    ctes = []
    for index, event_name in enumerate(steps):
        step_number = index + 1
        params[f'event_{step_number}'] = event_name.strip()
        if index == 0:
            ctes.append(f'''step_{step_number} AS (
                SELECT session_id,MIN(occurred_at) AS at FROM events
                WHERE project_id=:id AND name=:event_{step_number} AND occurred_at>=:since AND occurred_at<:until
                    AND session_id IS NOT NULL
                GROUP BY session_id
            )''')
        else:
            previous = step_number - 1
            ctes.append(f'''step_{step_number} AS (
                SELECT p.session_id,MIN(e.occurred_at) AS at FROM step_{previous} p
                JOIN events e ON e.project_id=:id AND e.session_id=p.session_id
                    AND e.name=:event_{step_number} AND e.occurred_at>=p.at
                    AND e.occurred_at>=:since AND e.occurred_at<:until
                GROUP BY p.session_id
            )''')
    count_columns = ','.join(f'(SELECT COUNT(*) FROM step_{i}) AS count_{i}' for i in range(1, len(steps) + 1))
    with engine.connect() as db:
        owned(db, project_id, user['id'])
        counts = db.execute(text(f"WITH {','.join(ctes)} SELECT {count_columns}"), params).mappings().one()
    output = []
    previous_count = None
    for index, event_name in enumerate(steps, start=1):
        count = int(counts[f'count_{index}'] or 0)
        conversion = None if previous_count is None else (round(count / previous_count, 4) if previous_count else 0)
        output.append({'event_name':event_name.strip(), 'count':count, 'conversion_from_previous':conversion})
        previous_count = count
    return {'steps':output,'days':days,'start':start_at.date().isoformat(),'end':(end_at-timedelta(microseconds=1)).date().isoformat()}


def validate_goal_event(db, project_id, event_name):
    exists = db.execute(text('SELECT 1 FROM events WHERE project_id=:id AND name=:name LIMIT 1'), {'id':project_id, 'name':event_name}).first()
    if not exists:
        raise HTTPException(422, 'Choose an event that has been observed for this project')


@app.get('/api/projects/{project_id}/goal-events')
async def project_goal_events(project_id: str, user=Depends(session_user)):
    with engine.connect() as db:
        owned(db, project_id, user['id'])
        rows = db.execute(text('''
            SELECT name AS label,COUNT(*) AS count
            FROM events WHERE project_id=:id
            GROUP BY name ORDER BY count DESC,name LIMIT 100
        '''), {'id':project_id}).mappings().all()
    return [{'label':row['label'],'count':int(row['count'])} for row in rows]


@app.get('/api/projects/{project_id}/goals')
async def project_goals(project_id: str, days: int = 30, start: date | None = None, end: date | None = None, user=Depends(session_user)):
    if days not in (7,30,90): raise HTTPException(422, 'Unsupported date range')
    if (start is None) != (end is None): raise HTTPException(422, 'start and end must be provided together')
    start_at, end_at, days = report_window(days, start, end)
    with engine.connect() as db:
        owned(db, project_id, user['id'])
        rows = db.execute(text('''
            SELECT g.id,g.name,g.event_name,g.target_count,g.created_at,
                   COUNT(e.id) AS current_count
            FROM project_goals g
            LEFT JOIN events e ON e.project_id=g.project_id AND e.name=g.event_name
                AND e.occurred_at>=:since AND e.occurred_at<:until
            WHERE g.project_id=:id
            GROUP BY g.id,g.name,g.event_name,g.target_count,g.created_at
            ORDER BY g.created_at DESC,g.name
        '''), {'id':project_id, 'since':stamp(start_at), 'until':stamp(end_at)}).mappings().all()
    return [{'id':row['id'],'name':row['name'],'event_name':row['event_name'],'target_count':int(row['target_count']),
             'current_count':int(row['current_count'] or 0),'progress':min(1, int(row['current_count'] or 0) / int(row['target_count'])),
             'created_at':row['created_at'],'start':start_at.date().isoformat(),'end':(end_at-timedelta(microseconds=1)).date().isoformat()}
            for row in rows]


@app.post('/api/projects/{project_id}/goals', status_code=201)
async def create_project_goal(project_id: str, data: GoalInput, user=Depends(session_user)):
    name = data.name.strip()
    event_name = data.event_name.strip()
    if not name or not event_name: raise HTTPException(422, 'Goal name and event are required')
    goal_id = str(uuid4())
    created_at = stamp(now())
    try:
        with engine.begin() as db:
            owned(db, project_id, user['id'])
            validate_goal_event(db, project_id, event_name)
            db.execute(text('INSERT INTO project_goals (id,project_id,name,event_name,target_count,created_at) VALUES (:id,:project,:name,:event,:target,:created)'),
                       {'id':goal_id,'project':project_id,'name':name,'event':event_name,'target':data.target_count,'created':created_at})
    except IntegrityError as exc:
        raise HTTPException(409, 'A goal with this name already exists for the project') from exc
    return {'id':goal_id,'name':name,'event_name':event_name,'target_count':data.target_count,'current_count':0,'progress':0,'created_at':created_at}


@app.patch('/api/projects/{project_id}/goals/{goal_id}')
async def update_project_goal(project_id: str, goal_id: str, data: GoalInput, user=Depends(session_user)):
    name = data.name.strip()
    event_name = data.event_name.strip()
    if not name or not event_name: raise HTTPException(422, 'Goal name and event are required')
    try:
        with engine.begin() as db:
            owned(db, project_id, user['id'])
            validate_goal_event(db, project_id, event_name)
            result = db.execute(text('UPDATE project_goals SET name=:name,event_name=:event,target_count=:target WHERE id=:goal AND project_id=:project'),
                                {'name':name,'event':event_name,'target':data.target_count,'goal':goal_id,'project':project_id})
            if result.rowcount == 0: raise HTTPException(404, 'Goal not found')
    except IntegrityError as exc:
        raise HTTPException(409, 'A goal with this name already exists for the project') from exc
    return {'id':goal_id,'name':name,'event_name':event_name,'target_count':data.target_count}


@app.delete('/api/projects/{project_id}/goals/{goal_id}', status_code=204)
async def delete_project_goal(project_id: str, goal_id: str, user=Depends(session_user)):
    with engine.begin() as db:
        owned(db, project_id, user['id'])
        result = db.execute(text('DELETE FROM project_goals WHERE id=:goal AND project_id=:project'), {'goal':goal_id,'project':project_id})
        if result.rowcount == 0: raise HTTPException(404, 'Goal not found')
    return Response(status_code=204)


# Vercel access is per Zappa account, encrypted at rest, and never sent to the browser.
def vercel_cipher():
    if not all((VERCEL_INTEGRATION_SLUG, VERCEL_INTEGRATION_CLIENT_ID, VERCEL_INTEGRATION_CLIENT_SECRET, VERCEL_TOKEN_KEY)):
        raise HTTPException(503, 'Vercel integration is not configured')
    try: return Fernet(VERCEL_TOKEN_KEY.encode())
    except ValueError: raise HTTPException(503, 'Vercel encryption key is invalid')

def vercel_connection(user_id):
    with engine.connect() as db:
        row = db.execute(text('SELECT encrypted_token, team_id FROM vercel_connections WHERE user_id=:user'), {'user':user_id}).mappings().first()
    if not row: raise HTTPException(401, 'Connect Vercel first')
    try: return vercel_cipher().decrypt(row['encrypted_token'].encode()).decode(), row['team_id']
    except (InvalidToken, UnicodeError): raise HTTPException(503, 'Vercel connection cannot be decrypted; reconnect Vercel')

async def vercel_request(token, team_id, method, path, body=None, query=None):
    try:
        async with httpx.AsyncClient(base_url='https://api.vercel.com', timeout=15) as client:
            params = dict(query or {})
            if team_id: params['teamId'] = team_id
            response = await client.request(method, path, headers={'Authorization':'Bearer '+token}, params=params, json=body)
        if response.status_code in (401,403): raise HTTPException(403, 'Vercel access was denied; reconnect or review the integration permissions')
        if response.status_code == 404: raise HTTPException(404, 'Vercel project not found or not accessible')
        if response.status_code >= 400: raise HTTPException(502, 'Vercel could not process this request')
        if response.status_code == 204: return {}
        return response.json()
    except httpx.RequestError as exc: raise HTTPException(503, 'Could not connect to Vercel') from exc

@app.get('/api/vercel/status')
async def vercel_status(user=Depends(session_user)):
    configured = all((VERCEL_INTEGRATION_SLUG, VERCEL_INTEGRATION_CLIENT_ID, VERCEL_INTEGRATION_CLIENT_SECRET, VERCEL_TOKEN_KEY))
    with engine.connect() as db:
        connected = db.execute(text('SELECT 1 FROM vercel_connections WHERE user_id=:id'), {'id':user['id']}).first() is not None
    return {'configured':bool(configured), 'connected':connected}

@app.get('/api/vercel/connect')
async def vercel_connect(user=Depends(session_user)):
    cipher = vercel_cipher(); state = secrets.token_urlsafe(32)
    with engine.begin() as db: db.execute(text('INSERT INTO oauth_states VALUES (:state,:expires)'), {'state':digest(state),'expires':stamp(now()+timedelta(minutes=10))})
    response = RedirectResponse('https://vercel.com/integrations/'+VERCEL_INTEGRATION_SLUG+'/new?'+urlencode({'state':state}), status_code=302)
    response.set_cookie('Zappa_vercel_state', cipher.encrypt(json.dumps({'state':state,'user_id':user['id']}).encode()).decode(), httponly=True, secure=SECURE, samesite='lax', max_age=600, path='/')
    return response

@app.get('/api/vercel/callback')
async def vercel_callback(code: str, state: str, next: str | None = None, Zappa_vercel_state: str | None = Cookie(default=None), user=Depends(session_user)):
    cipher = vercel_cipher()
    target = FRONTEND_URL+'/dashboard'
    if next:
        parsed = urlsplit(next)
        if parsed.scheme != 'https' or parsed.hostname != 'vercel.com' or parsed.username or parsed.password:
            raise HTTPException(400, 'Invalid Vercel completion URL')
        target = next + ('&' if parsed.query else '?') + urlencode({'state':state})
    try:
        data = json.loads(cipher.decrypt((Zappa_vercel_state or '').encode(), ttl=600))
        if data['user_id'] != user['id'] or not secrets.compare_digest(data['state'], state): raise ValueError()
    except (InvalidToken, ValueError, KeyError, TypeError): raise HTTPException(400, 'Invalid or expired Vercel connection request')
    with engine.begin() as db:
        result = db.execute(text('DELETE FROM oauth_states WHERE state_hash=:state AND expires_at>:now'), {'state':digest(state), 'now':stamp(now())})
        if result.rowcount != 1: raise HTTPException(400, 'Vercel connection request has expired')
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post('https://api.vercel.com/v2/oauth/access_token', data={'client_id':VERCEL_INTEGRATION_CLIENT_ID,'client_secret':VERCEL_INTEGRATION_CLIENT_SECRET,'code':code,'redirect_uri':PUBLIC_API_URL+'/api/vercel/callback'})
        if response.status_code != 200: raise HTTPException(400, 'Vercel authorization failed; try connecting again')
        token_data = response.json(); token = token_data.get('access_token'); team = token_data.get('team_id')
        if not isinstance(token, str) or not token: raise HTTPException(400, 'Vercel did not return an access token')
    except (httpx.RequestError, ValueError) as exc: raise HTTPException(503, 'Could not connect to Vercel') from exc
    with engine.begin() as db:
        db.execute(text('DELETE FROM project_vercel WHERE user_id=:user'), {'user':user['id']})
        db.execute(text('INSERT INTO vercel_connections (user_id,encrypted_token,team_id) VALUES (:user,:token,:team) ON CONFLICT (user_id) DO UPDATE SET encrypted_token=:token,team_id=:team'), {'user':user['id'],'token':cipher.encrypt(token.encode()).decode(),'team':team})
    response = RedirectResponse(target, status_code=302)
    response.delete_cookie('Zappa_vercel_state', path='/')
    return response

@app.post('/api/vercel/disconnect')
async def vercel_disconnect(user=Depends(session_user)):
    with engine.begin() as db:
        db.execute(text('DELETE FROM project_vercel WHERE user_id=:user'), {'user':user['id']})
        db.execute(text('DELETE FROM vercel_connections WHERE user_id=:user'), {'user':user['id']})
    return {'ok':True}

@app.get('/api/vercel/projects')
async def vercel_projects(user=Depends(session_user)):
    token, team = vercel_connection(user['id'])
    result = await vercel_request(token, team, 'GET', '/v9/projects', query={'limit':100})
    return {'projects':[{'id':p['id'],'name':p['name']} for p in result.get('projects', [])], 'has_more':bool(result.get('pagination', {}).get('next'))}

class VercelProjectInput(BaseModel):
    vercel_project_id: str = Field(pattern=r'^prj_[A-Za-z0-9]+$', max_length=128)

@app.post('/api/projects/{project_id}/vercel')
async def link_vercel_project(project_id: str, data: VercelProjectInput, user=Depends(session_user)):
    with engine.connect() as db: owned(db, project_id, user['id'])
    token, team = vercel_connection(user['id'])
    await vercel_request(token, team, 'GET', '/v9/projects/'+data.vercel_project_id)
    with engine.begin() as db:
        owned(db, project_id, user['id'])
        db.execute(text('INSERT INTO project_vercel VALUES (:project,:user,:vercel) ON CONFLICT (project_id) DO UPDATE SET user_id=:user,vercel_project_id=:vercel'), {'project':project_id,'user':user['id'],'vercel':data.vercel_project_id})
    return {'vercel_project_id':data.vercel_project_id}

def linked_vercel_project(project_id, user_id):
    with engine.connect() as db:
        owned(db, project_id, user_id)
        row = db.execute(text('SELECT vercel_project_id FROM project_vercel WHERE project_id=:project AND user_id=:user'), {'project':project_id,'user':user_id}).first()
    if not row: raise HTTPException(404, 'No Vercel project linked')
    return row[0]

def git_settings(project):
    comments = project.get('gitComments') or {}; options = project.get('gitProviderOptions') or {}
    consolidated = options.get('consolidatedGitCommitStatus') or {}
    deployments = options.get('createDeployments')
    return {'on_commit':comments.get('onCommit'), 'on_pull_request':comments.get('onPullRequest'), 'git_lfs':project.get('gitLFS'), 'require_verified_commits':options.get('requireVerifiedCommits'), 'repository_dispatch_events':None if 'disableRepositoryDispatchEvents' not in options else not options['disableRepositoryDispatchEvents'], 'deployment_status_events':(deployments == 'enabled') if deployments in ('enabled', 'disabled') else None, 'git_commit_status':options.get('gitCommitStatus', True), 'consolidated_commit_status':consolidated.get('enabled'), 'soft_failures':None if 'propagateFailures' not in consolidated else not consolidated['propagateFailures']}

@app.get('/api/projects/{project_id}/vercel/git')
async def get_vercel_git(project_id: str, user=Depends(session_user)):
    provider_id = linked_vercel_project(project_id, user['id']); token, team = vercel_connection(user['id'])
    project = await vercel_request(token, team, 'GET', '/v9/projects/'+provider_id)
    return {'project':{'id':project['id'],'name':project['name']}, 'settings':git_settings(project)}

class VercelGitInput(BaseModel):
    on_commit: bool | None = None
    on_pull_request: bool | None = None
    git_lfs: bool | None = None
    require_verified_commits: bool | None = None
    repository_dispatch_events: bool | None = None
    deployment_status_events: bool | None = None
    git_commit_status: bool | None = None
    consolidated_commit_status: bool | None = None
    soft_failures: bool | None = None

@app.patch('/api/projects/{project_id}/vercel/git')
async def update_vercel_git(project_id: str, data: VercelGitInput, user=Depends(session_user)):
    provider_id = linked_vercel_project(project_id, user['id']); token, team = vercel_connection(user['id'])
    old = await vercel_request(token, team, 'GET', '/v9/projects/'+provider_id)
    changes = data.model_dump(exclude_none=True)
    if not changes: raise HTTPException(422, 'Select a setting to update')
    inherited_settings = {'require_verified_commits', 'repository_dispatch_events'}
    if any(git_settings(old).get(key) is None and key not in inherited_settings for key in changes): raise HTTPException(422, 'That setting is not available for this Vercel project')
    body = {}
    if 'on_commit' in changes or 'on_pull_request' in changes:
        body['gitComments'] = {key:value for key,value in (old.get('gitComments') or {}).items() if key in ('onCommit','onPullRequest')}
        if 'on_commit' in changes: body['gitComments']['onCommit'] = changes['on_commit']
        if 'on_pull_request' in changes: body['gitComments']['onPullRequest'] = changes['on_pull_request']
    if 'git_lfs' in changes: body['gitLFS'] = changes['git_lfs']
    if any(key in changes for key in ('require_verified_commits', 'repository_dispatch_events', 'deployment_status_events', 'git_commit_status', 'consolidated_commit_status', 'soft_failures')):
        body['gitProviderOptions'] = {key:value for key,value in (old.get('gitProviderOptions') or {}).items() if key in ('requireVerifiedCommits','disableRepositoryDispatchEvents','createDeployments','gitCommitStatus','consolidatedGitCommitStatus')}
        if 'require_verified_commits' in changes: body['gitProviderOptions']['requireVerifiedCommits'] = changes['require_verified_commits']
        if 'repository_dispatch_events' in changes: body['gitProviderOptions']['disableRepositoryDispatchEvents'] = not changes['repository_dispatch_events']
        if 'deployment_status_events' in changes: body['gitProviderOptions']['createDeployments'] = 'enabled' if changes['deployment_status_events'] else 'disabled'
        if 'git_commit_status' in changes: body['gitProviderOptions']['gitCommitStatus'] = changes['git_commit_status']
        if 'consolidated_commit_status' in changes or 'soft_failures' in changes:
            consolidated = dict(body['gitProviderOptions'].get('consolidatedGitCommitStatus') or {})
            if 'consolidated_commit_status' in changes: consolidated['enabled'] = changes['consolidated_commit_status']
            if 'soft_failures' in changes: consolidated['propagateFailures'] = not changes['soft_failures']
            body['gitProviderOptions']['consolidatedGitCommitStatus'] = consolidated
    updated = await vercel_request(token, team, 'PATCH', '/v9/projects/'+provider_id, body)
    return {'project':{'id':updated['id'],'name':updated['name']}, 'settings':git_settings(updated)}

class DeployHookInput(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    ref: str = Field(min_length=1, max_length=200)

@app.get('/api/projects/{project_id}/vercel/hooks')
async def get_vercel_hooks(project_id: str, response: Response, user=Depends(session_user)):
    provider_id = linked_vercel_project(project_id, user['id']); token, team = vercel_connection(user['id'])
    project = await vercel_request(token, team, 'GET', '/v9/projects/'+provider_id)
    hooks = (project.get('link') or {}).get('deployHooks') or []
    response.headers['Cache-Control'] = 'no-store'
    return {'hooks':[{'id':hook['id'],'name':hook['name'],'ref':hook['ref']} for hook in hooks]}

@app.post('/api/projects/{project_id}/vercel/hooks')
async def create_vercel_hook(project_id: str, data: DeployHookInput, response: Response, user=Depends(session_user)):
    name, ref = data.name.strip(), data.ref.strip()
    if not name or not ref or any(ord(c) < 32 for c in name+ref): raise HTTPException(422, 'Enter a valid name and branch')
    provider_id = linked_vercel_project(project_id, user['id']); token, team = vercel_connection(user['id'])
    project = await vercel_request(token, team, 'POST', '/v2/projects/'+provider_id+'/deploy-hooks', {'name':name,'ref':ref})
    hooks = (project.get('link') or {}).get('deployHooks') or []
    hook = next((item for item in reversed(hooks) if item.get('name') == name and item.get('ref') == ref), None)
    if not hook: raise HTTPException(502, 'Vercel created the hook but did not return its details; refresh before retrying')
    url = urlsplit(hook.get('url', ''))
    if url.scheme != 'https' or url.hostname != 'api.vercel.com': raise HTTPException(502, 'Vercel returned an invalid hook URL; check Vercel before retrying')
    response.headers['Cache-Control'] = 'no-store'
    return {'hook':{'id':hook['id'],'name':hook['name'],'ref':hook['ref'],'url':hook['url']}}

@app.delete('/api/projects/{project_id}/vercel/hooks/{hook_id}')
async def delete_vercel_hook(project_id: str, hook_id: str, user=Depends(session_user)):
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', hook_id): raise HTTPException(422, 'Invalid hook ID')
    provider_id = linked_vercel_project(project_id, user['id']); token, team = vercel_connection(user['id'])
    await vercel_request(token, team, 'DELETE', '/v2/projects/'+provider_id+'/deploy-hooks/'+hook_id)
    return {'ok':True}
