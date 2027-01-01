"""Durable, deduplicated transactional waitlist confirmations via Resend."""
import asyncio
import json
import logging
import os
from datetime import datetime, timedelta, timezone
from email.utils import parseaddr
from uuid import uuid4

import business_settings
import httpx
from sqlalchemy import text

log = logging.getLogger('zappa.waitlist_email')
SUBJECT = 'You’re on the Zappa waitlist'
TEXT = ('You’re on the list!\n\n'
        'Thanks for joining the Zappa waitlist. We’ll email you when early access opens.\n\n'
        'Zappa is cookie-free web analytics for the things you build.\n'
        'No action is needed — your place is saved.\n\n'
        'You received this confirmation because this address joined the Zappa waitlist.\n'
        'If this wasn’t you, you can ignore this email.\n\nhttps://www.zappa.in')
HTML = '''<!doctype html><html lang="en"><head><meta charset="utf-8"><title>You’re on the Zappa waitlist</title></head>
<body style="margin:0;background:#f5f4f0;color:#24231f;font-family:Arial,sans-serif">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0"><tr><td style="padding:40px 20px">
<table role="presentation" style="max-width:560px;margin:auto" width="100%" cellspacing="0" cellpadding="0"><tr><td style="padding:32px;background:#fff;border-radius:16px">
<p style="font-size:22px;font-weight:bold;color:#b84c32;margin:0 0 32px">zappa</p>
<h1 style="font-size:30px;line-height:1.2;margin:0 0 20px">You’re on the list!</h1>
<p style="font-size:16px;line-height:1.7">Thanks for joining the Zappa waitlist. We’ll email you when early access opens.</p>
<p style="font-size:16px;line-height:1.7">Cookie-free web analytics for the things you build. No action is needed — your place is saved.</p>
<p style="margin:28px 0"><a href="https://www.zappa.in" style="color:#a3422d">Visit Zappa →</a></p>
<p style="font-size:13px;line-height:1.7;color:#65615b">You received this confirmation because this address joined the Zappa waitlist. If this wasn’t you, you can ignore this email.</p>
</td></tr></table></td></tr></table></body></html>'''


def configuration():
    if os.getenv('RESEND_DELIVERY_ENABLED','true').lower()!='true':
        return None
    key = os.getenv('RESEND_API_KEY', '').strip()
    sender = os.getenv('RESEND_FROM_EMAIL', '').strip()
    _, address = parseaddr(sender)
    if not key or not sender or '\r' in sender or '\n' in sender or '@' not in address:
        return None
    return key, sender


def enqueue(db, email, at, manage_token=None):
    """Call in the same transaction as a NEW consented signup; no historical blast."""
    db.execute(text('''INSERT INTO waitlist_email_outbox
        (id,email,status,attempts,created_at,next_attempt_at,payload)
        VALUES (:id,:email,'pending',0,:at,:at,:payload) ON CONFLICT (email) DO NOTHING'''),
        {'id': str(uuid4()), 'email': email, 'at': at,
         'payload':json.dumps(confirmation_payload(email,manage_token,business_settings.read(db))) if manage_token else None})


def confirmation_payload(email,manage_token=None,business=None):
    config=configuration()
    sender=config[1] if config else (os.getenv('RESEND_FROM_EMAIL','').strip() or 'Zappa <hello@zappa.in>')
    business=business or business_settings.DEFAULTS
    base=os.getenv('FRONTEND_URL','https://www.zappa.in').rstrip('/')
    link=base+'/waitlist/preferences?token='+manage_token if manage_token else None
    footer_html,footer_text=business_settings.footer(business,link)
    payload={'from':sender,'to':[email],'subject':SUBJECT,'html':HTML.replace('</body>',footer_html+'</body>'),
             'text':TEXT+'\n\n'+footer_text,'reply_to':business['support_email']}

    return payload


async def resend_request(payload, key, idempotency_key):
    async with httpx.AsyncClient(timeout=5, follow_redirects=False) as client:
        response = await client.post('https://api.resend.com/emails',
            headers={'Authorization': 'Bearer ' + key, 'Idempotency-Key': idempotency_key},
            json=payload)
        return response.status_code, response.text


def utc(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


async def process_pending(engine, send=None, *, email=None, limit=10):
    config = configuration()
    if not config:
        return 0  # Keep signups queued until private server configuration exists.
    key, sender = config
    send = send or resend_request
    at = datetime.now(timezone.utc)
    where = "(status='pending' OR status='sending') AND next_attempt_at<=:at"
    params = {'at': at}
    if email is not None:
        where += ' AND email=:email'
        params['email'] = email
    with engine.begin() as db:
        rows = db.execute(text('SELECT id FROM waitlist_email_outbox WHERE ' + where +
            ' ORDER BY created_at LIMIT :limit'), {**params, 'limit': min(max(limit, 1), 20)}).scalars().all()
    accepted = 0
    for job_id in rows:
        # Conditional UPDATE is an atomic claim across API instances and cron.
        with engine.begin() as db:
            row = db.execute(text('''UPDATE waitlist_email_outbox SET status='sending',
                attempts=attempts+1,first_attempt_at=COALESCE(first_attempt_at,:at),
                next_attempt_at=:lease WHERE id=:id AND
                (status='pending' OR status='sending') AND next_attempt_at<=:at
                RETURNING id,email,attempts,first_attempt_at,payload'''),
                {'id': job_id, 'at': at, 'lease': at + timedelta(minutes=5)}).mappings().first()
        if row is None:
            continue
        status, error, message_id = 'failed', 'retry_window_expired', None
        if row['attempts'] <= 5 and at - utc(row['first_attempt_at']) < timedelta(hours=23):
            try:
                code, body = await asyncio.wait_for(send(
                    json.loads(row['payload']) if row['payload'] else confirmation_payload(row['email']),
                    key, 'waitlist-welcome/' + row['id']), timeout=6)
                data = json.loads(body) if 200 <= code < 300 else {}
                if 200 <= code < 300 and isinstance(data, dict) and isinstance(data.get('id'), str) and data['id']:
                    status, error, message_id = 'sent', None, data['id']
                    accepted += 1
                elif code == 429 or code >= 500:
                    status, error = 'pending', 'provider_temporary'
                else:
                    error = 'provider_rejected'
            except (httpx.HTTPError, asyncio.TimeoutError, OSError):
                status, error = 'pending', 'transport_temporary'
            except (ValueError, TypeError):
                status, error = 'pending', 'invalid_provider_response'
            except Exception:
                # Never record provider bodies, recipient addresses, or keys in logs.
                status, error = 'pending', 'transport_temporary'
        if row['attempts'] >= 5 and status == 'pending':
            status = 'failed'
        with engine.begin() as db:
            db.execute(text('''UPDATE waitlist_email_outbox SET status=:status,
                last_error=:error,resend_message_id=:message_id,next_attempt_at=:next,
                sent_at=:sent_at WHERE id=:id AND status='sending' AND attempts=:attempts'''),
                {'id': job_id, 'attempts': row['attempts'], 'status': status, 'error': error,
                 'message_id': message_id, 'next': at + timedelta(minutes=2 ** row['attempts']),
                 'sent_at': at if status == 'sent' else None})
        if error:
            log.warning('Waitlist confirmation %s: %s', status, error)
        if status=='pending': break  # Retry later instead of blocking all request-scoped DB users.
    return accepted
