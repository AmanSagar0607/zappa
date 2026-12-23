"""Server-only Clerk directory synchronization. Never imports the live API or database."""
import json
import os
import re
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import JSON, bindparam, text


def utcnow():
    return datetime.now(timezone.utc)


def aware(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace('Z', '+00:00'))
    return value.replace(tzinfo=timezone.utc) if value and value.tzinfo is None else value


def timestamp(milliseconds):
    if not isinstance(milliseconds, (int, float)) or isinstance(milliseconds, bool):
        return None
    try:
        return datetime.fromtimestamp(milliseconds / 1000, timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None


def clean(value, limit):
    if not isinstance(value, str):
        return None
    return ''.join(c for c in value.strip() if ord(c) >= 32 and ord(c) != 127)[:limit] or None


def profile_values(user):
    user_id = user.get('id')
    if not isinstance(user_id, str) or not re.fullmatch(r'user_[A-Za-z0-9_-]{1,240}', user_id):
        raise ValueError('Invalid Clerk user identifier')
    created, updated = timestamp(user.get('created_at')), timestamp(user.get('updated_at'))
    if not created or not updated:
        raise ValueError('Clerk user timestamps are required')
    emails = user.get('email_addresses') or []
    primary = next((item for item in emails if item.get('id') == user.get('primary_email_address_id')), None)
    email = clean(primary.get('email_address'), 320) if primary else None
    name = clean(' '.join(filter(None, (clean(user.get('first_name'), 255), clean(user.get('last_name'), 255)))), 255)
    methods = set()
    for account in user.get('external_accounts') or []:
        provider = clean(account.get('provider'), 64)
        if provider and re.fullmatch(r'[A-Za-z0-9_-]{1,64}', provider):
            methods.add(provider)
    if user.get('password_enabled') is True:
        methods.add('password')
    if user.get('passkeys') or user.get('passkey_enabled') is True:
        methods.add('passkey')
    return {'id': user_id, 'handle': clean(user.get('username'), 255) or name or user_id,
            'name': name, 'email': email, 'signup': created,
            'last_sign_in': timestamp(user.get('last_sign_in_at')),
            'methods': sorted(methods), 'updated': updated,
            'event_ms': int(user['updated_at'])}


def upsert_profile(db, user, *, seen_at=None):
    values = profile_values(user)
    values.update({'at': utcnow(), 'seen': seen_at})
    # Clerk IDs are never reused after deletion. A tombstone is permanent;
    # in particular an old directory page must not resurrect a deleted account.
    statement = text('''INSERT INTO clerk_profiles
        (clerk_id,display_handle,created_at,full_name,email,signup_at,last_sign_in_at,
         available_methods,clerk_updated_at,synced_at,sync_seen_at,source_event_ms)
        VALUES (:id,:handle,:at,:name,:email,:signup,:last_sign_in,:methods,:updated,:at,:seen,:event_ms)
        ON CONFLICT (clerk_id) DO UPDATE SET display_handle=:handle,full_name=:name,
          email=:email,signup_at=:signup,last_sign_in_at=:last_sign_in,
          available_methods=:methods,clerk_updated_at=:updated,synced_at=:at,
          sync_seen_at=COALESCE(:seen,clerk_profiles.sync_seen_at),source_event_ms=:event_ms
        WHERE clerk_profiles.deleted_at IS NULL
          AND (clerk_profiles.source_event_ms IS NULL OR clerk_profiles.source_event_ms<=:event_ms)''')
    db.execute(statement.bindparams(bindparam('methods', type_=JSON)), values)
    # Original signup strategy is deliberately left NULL: linked authentication
    # methods on a current User object are not proof of the original strategy.
    if seen_at is not None:
        db.execute(text('UPDATE clerk_profiles SET sync_seen_at=:seen WHERE clerk_id=:id AND deleted_at IS NULL'),
                   {'id': values['id'], 'seen': seen_at})


def tombstone_profile(db, user_id, event_ms):
    if not isinstance(user_id, str) or not re.fullmatch(r'user_[A-Za-z0-9_-]{1,240}', user_id):
        raise ValueError('Invalid Clerk user identifier')
    at = timestamp(event_ms)
    if at is None:
        raise ValueError('Deletion timestamp is required')
    db.execute(text('''INSERT INTO clerk_profiles
        (clerk_id,display_handle,created_at,deleted_at,source_event_ms,synced_at)
        VALUES (:id,:id,:now,:at,:event_ms,:now)
        ON CONFLICT (clerk_id) DO UPDATE SET deleted_at=:at,full_name=NULL,email=NULL,
            available_methods=NULL,signup_method=NULL,source_event_ms=:event_ms,synced_at=:now
        WHERE clerk_profiles.source_event_ms IS NULL OR clerk_profiles.source_event_ms<=:event_ms'''),
        {'id': user_id, 'at': at, 'event_ms': int(event_ms), 'now': utcnow()})


def process_webhook(db, event, event_id, *, delivery_timestamp=None):
    """Apply an already Svix-verified delivery atomically and idempotently."""
    if not isinstance(event, dict):
        raise ValueError('Invalid Clerk identity event')
    event_type = event.get('type')
    if event_type not in ('user.created', 'user.updated', 'user.deleted'):
        return False
    if not isinstance(event_id, str) or not event_id or len(event_id) > 255:
        raise ValueError('Webhook delivery identifier is required')
    inserted = db.execute(text('''INSERT INTO clerk_webhook_receipts (event_id,received_at)
        VALUES (:id,:at) ON CONFLICT (event_id) DO NOTHING'''), {'id': event_id, 'at': utcnow()})
    if not inserted.rowcount:
        return False
    user = event.get('data') or {}
    if not isinstance(user, dict):
        raise ValueError('Invalid Clerk identity event')
    # Serialize checkpoint deltas with other deliveries and full sync claims.
    lock = ' FOR UPDATE' if db.dialect.name == 'postgresql' else ''
    db.execute(text("SELECT id FROM admin_identity_sync WHERE id='clerk'" + lock)).first()
    membership = text('''SELECT COUNT(*) FROM clerk_profiles WHERE clerk_id=:id
        AND signup_at IS NOT NULL AND deleted_at IS NULL''')
    identity = {'id': user.get('id')}
    before = db.execute(membership, identity).scalar_one()
    if event_type == 'user.deleted':
        # Clerk event timestamps are milliseconds. Use the signed Svix delivery
        # timestamp only for legacy deletion payloads that lack this field.
        event_ms = event.get('timestamp')
        if timestamp(event_ms) is None:
            try:
                event_ms = int(delivery_timestamp) * 1000
            except (ValueError, TypeError):
                raise ValueError('Deletion timestamp is required') from None
        tombstone_profile(db, user.get('id'), event_ms)
    else:
        upsert_profile(db, user)
    after = db.execute(membership, identity).scalar_one()
    if after != before:
        db.execute(text('''UPDATE admin_identity_sync SET clerk_total=clerk_total+:delta
            WHERE id='clerk' AND status='ready' AND clerk_total IS NOT NULL'''),
            {'delta': after - before})
    return True


def record_activity(db, user_id, at=None):
    at = at or utcnow()
    db.execute(text('''UPDATE clerk_profiles SET last_app_activity_at=:at
        WHERE clerk_id=:id AND deleted_at IS NULL
        AND (last_app_activity_at IS NULL OR last_app_activity_at<:cutoff)'''),
        {'id': user_id, 'at': at, 'cutoff': at - timedelta(minutes=1)})


class ClerkDirectory:
    """Bounded REST client; the key stays on the server and is never logged."""
    def __init__(self, secret=None, transport=None):
        self.secret = secret if secret is not None else os.getenv('CLERK_SECRET_KEY', '')
        if not self.secret:
            raise ValueError('CLERK_SECRET_KEY is required for directory synchronization')
        self.transport = transport

    def __enter__(self):
        self.client = httpx.Client(base_url='https://api.clerk.com/v1/',
            headers={'Authorization': 'Bearer ' + self.secret}, timeout=15,
            follow_redirects=False, transport=self.transport)
        return self

    def __exit__(self, *args):
        self.client.close()

    def count(self):
        response = self.client.get('users/count')
        response.raise_for_status()
        value = response.json().get('total_count')
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise ValueError('Invalid Clerk count response')
        return value

    def page(self, offset, limit=100):
        response = self.client.get('users', params={'limit': limit, 'offset': offset, 'order_by': '+created_at'})
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, list) or len(data) > limit:
            raise ValueError('Invalid Clerk directory response')
        return data


def synchronize(engine, directory, *, max_users=1_000_000):
    """Full rerunnable reconciliation; a partial run never claims to be ready."""
    started = utcnow()
    with engine.begin() as db:
        # The claim is a single conditional UPSERT, including first use. A
        # SELECT-before-INSERT race would let two snapshots delete each other's
        # unseen profiles. Interrupted claims expire after one hour.
        claimed = db.execute(text('''INSERT INTO admin_identity_sync(id,status,started_at,error)
            VALUES ('clerk','running',:at,NULL) ON CONFLICT (id) DO UPDATE
            SET status='running',started_at=:at,error=NULL
            WHERE admin_identity_sync.status<>'running' OR admin_identity_sync.started_at<:cutoff
            RETURNING id'''), {'at': started, 'cutoff': started - timedelta(hours=1)}).first()
        if not claimed:
            raise ValueError('Directory synchronization is already running')
    try:
        expected = directory.count()
        if expected > max_users:
            raise ValueError('Directory exceeds the configured synchronization bound')
        seen = set()
        offset = 0
        while True:
            if utcnow() - started > timedelta(minutes=50):
                raise ValueError('Directory synchronization timed out; retry synchronization')
            page = directory.page(offset, 100)
            if not page:
                break
            with engine.begin() as db:
                for user in page:
                    user_id = user.get('id')
                    if user_id in seen:
                        raise ValueError('Directory changed during pagination; retry synchronization')
                    seen.add(user_id)
                    if len(seen) > max_users:
                        raise ValueError('Directory exceeds the configured synchronization bound')
                    upsert_profile(db, user, seen_at=started)
            offset += len(page)
            if len(page) < 100:
                break
        after = directory.count()
        if after != expected or len(seen) != expected:
            raise ValueError('Clerk count changed or pagination was incomplete; retry synchronization')
        with engine.begin() as db:
            # Profiles created by webhook after this snapshot started are left
            # alone. A newer webhook beats an older directory observation.
            db.execute(text('''UPDATE clerk_profiles SET deleted_at=:at,full_name=NULL,
                    email=NULL,available_methods=NULL,signup_method=NULL
                WHERE deleted_at IS NULL AND (sync_seen_at IS NULL OR sync_seen_at<:at)
                AND (source_event_ms IS NULL OR source_event_ms<:ms)
                AND created_at<=:at'''), {'at': started, 'ms': int(started.timestamp() * 1000)})
            actual = db.execute(text('SELECT COUNT(*) FROM clerk_profiles WHERE deleted_at IS NULL')).scalar_one()
            if actual != expected:
                raise ValueError('Local directory did not reconcile with Clerk; retry synchronization')
            db.execute(text('''UPDATE admin_identity_sync SET status='ready',last_synced_at=:at,
                clerk_total=:total,error=NULL WHERE id='clerk' '''), {'at': utcnow(), 'total': expected})
        return {'status': 'ready', 'clerk_total': expected, 'local_total': actual}
    except Exception:
        # Errors are sanitized; httpx exceptions can include full URLs and the
        # response body must never be copied into an admin page or console.
        with engine.begin() as db:
            db.execute(text("UPDATE admin_identity_sync SET status='unavailable',error=:error WHERE id='clerk'"),
                       {'error': 'Directory synchronization failed. Check server configuration and retry.'})
        raise
