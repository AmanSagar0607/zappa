"""Read-only platform administration; every route requires a verified admin session."""
import csv
import io
import json
import logging
import os
import re
from datetime import date, datetime, time, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import text

from admin_identity import aware, utcnow

EXPORT_LIMIT = 10_000
PROFILE_COLUMNS = '''c.clerk_id AS id,c.full_name AS name,c.email,c.signup_method,
    c.available_methods,c.signup_at,c.last_sign_in_at,c.last_app_activity_at,
    COALESCE(u.project_count,0) AS project_count,COALESCE(u.event_count,0) AS event_count'''
USAGE_CTE = '''WITH event_usage AS (SELECT project_id,COUNT(*) AS event_count,
    MAX(occurred_at) AS last_event_at FROM events GROUP BY project_id),
    user_usage AS (SELECT p.user_id,COUNT(*) AS project_count,
      SUM(COALESCE(e.event_count,0)) AS event_count
      FROM projects p LEFT JOIN event_usage e ON e.project_id=p.id GROUP BY p.user_id) '''
USER_FROM = ' FROM clerk_profiles c LEFT JOIN user_usage u ON u.user_id=c.clerk_id '
USER_SORT = {'name': 'c.full_name', 'email': 'c.email', 'signup_at': 'c.signup_at',
             'last_sign_in_at': 'c.last_sign_in_at', 'project_count': 'COALESCE(u.project_count,0)',
             'event_count': 'COALESCE(u.event_count,0)', 'last_app_activity_at': 'c.last_app_activity_at'}
PROJECT_SORT = {'name': 'p.name', 'domain': 'p.domain', 'event_count': 'COALESCE(e.event_count,0)',
                'last_event_at': 'e.last_event_at', 'retention_days': 'p.retention_days'}
PROJECT_COLUMNS = '''p.id,p.name,p.domain,p.user_id AS owner_id,c.full_name AS owner_name,
    c.email AS owner_email,p.verified_at,p.retention_days,
    COALESCE(e.event_count,0) AS event_count,e.last_event_at'''
PROJECT_FROM = ''' FROM projects p LEFT JOIN clerk_profiles c ON c.clerk_id=p.user_id
    LEFT JOIN event_usage e ON e.project_id=p.id '''


def iso(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return aware(value).isoformat().replace('+00:00', 'Z')
    return str(value)


def user_json(row):
    result = dict(row)
    methods = result.get('available_methods')
    if isinstance(methods, str):
        try:
            methods = json.loads(methods)
        except (ValueError, TypeError):
            methods = []
    result['available_methods'] = methods if isinstance(methods, list) else []
    for key in ('signup_at', 'last_sign_in_at', 'last_app_activity_at'):
        result[key] = iso(result[key])
    for key in ('project_count', 'event_count'):
        result[key] = int(result[key] or 0)
    return result


def project_json(row):
    return {'id': row['id'], 'name': row['name'], 'domain': row['domain'],
            'owner': {'id': row['owner_id'], 'name': row['owner_name'], 'email': row['owner_email']},
            'verified': row['verified_at'] is not None, 'event_count': int(row['event_count']),
            'last_event_at': iso(row['last_event_at']), 'retention_days': row['retention_days']}


def like(value):
    return '%' + value.casefold().replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'


def csv_cell(value):
    result = '' if value is None else str(value)
    # Excel/Sheets interpret formulas even when CSV quoting is correct.
    if result.lstrip().startswith(('=', '+', '-', '@')) or result.startswith(('\t', '\r', '\n')):
        result = "'" + result
    return result


class AdminService:
    def __init__(self, engine, *, allowlist=None, system_snapshot=None, clock=utcnow):
        self.engine = engine
        self.allowlist = allowlist or (lambda: os.getenv('ADMIN_CLERK_USER_IDS', ''))
        self.system_snapshot = system_snapshot or (lambda: {})
        self.clock = clock

    def require_allowed(self, user):
        ids = {value.strip() for value in self.allowlist().split(',') if value.strip()}
        if not isinstance(user, dict) or user.get('id') not in ids:
            raise HTTPException(403, 'Administrator access required')
        return user

    def user_filter(self, q, method, signup_from, signup_to, active):
        conditions = ['c.deleted_at IS NULL']
        params = {}
        if q:
            conditions.append("(LOWER(COALESCE(c.full_name,'')) LIKE :q ESCAPE '\\' OR LOWER(COALESCE(c.email,'')) LIKE :q ESCAPE '\\' OR LOWER(c.clerk_id) LIKE :q ESCAPE '\\')")
            params['q'] = like(q.strip())
        if method == 'unknown':
            conditions.append("(c.signup_method IS NULL AND (c.available_methods IS NULL OR CAST(c.available_methods AS TEXT)='[]'))")
        elif method and method != 'all':
            if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', method):
                raise HTTPException(422, 'Unsupported authentication method')
            conditions.append('(c.signup_method=:method OR CAST(c.available_methods AS TEXT) LIKE :method_pattern)')
            params.update(method=method, method_pattern='%"' + method + '"%')
        if signup_from and signup_to and signup_from > signup_to:
            raise HTTPException(422, 'Signup start must be before signup end')
        if signup_from:
            conditions.append('c.signup_at>=:signup_from')
            params['signup_from'] = datetime.combine(signup_from, time.min, timezone.utc)
        if signup_to:
            conditions.append('c.signup_at<:signup_to')
            params['signup_to'] = datetime.combine(signup_to + timedelta(days=1), time.min, timezone.utc)
        if active not in ('all', '7d', '30d', 'never'):
            raise HTTPException(422, 'Unsupported activity filter')
        if active == 'never':
            conditions.append('c.last_app_activity_at IS NULL')
        elif active != 'all':
            conditions.append('c.last_app_activity_at>=:activity_since')
            params['activity_since'] = self.clock() - timedelta(days=7 if active == '7d' else 30)
        return ' WHERE ' + ' AND '.join(conditions), params

    def users(self, db, *, q='', method='', signup_from=None, signup_to=None, active='all',
              page=1, page_size=25, sort='signup_at', order='desc', export=False):
        if sort not in USER_SORT or order not in ('asc', 'desc'):
            raise HTTPException(422, 'Unsupported user sort')
        where, params = self.user_filter(q, method, signup_from, signup_to, active)
        total = db.execute(text(USAGE_CTE + 'SELECT COUNT(*)' + USER_FROM + where), params).scalar_one()
        if export and total > EXPORT_LIMIT:
            raise HTTPException(413, f'Narrow filters to export at most {EXPORT_LIMIT:,} users')
        field = USER_SORT[sort]
        params.update(limit=EXPORT_LIMIT if export else page_size, offset=0 if export else (page - 1) * page_size)
        rows = db.execute(text(USAGE_CTE + 'SELECT ' + PROFILE_COLUMNS + USER_FROM + where +
            f' ORDER BY CASE WHEN {field} IS NULL THEN 1 ELSE 0 END,{field} {order},c.clerk_id ASC LIMIT :limit OFFSET :offset'), params).mappings().all()
        return {'rows': [user_json(row) for row in rows], 'total': int(total), 'page': page, 'page_size': page_size,
                'identity_sync': self.identity_status(db)}

    def projects(self, db, *, q='', verified='all', page=1, page_size=25, sort='event_count', order='desc', owner=None):
        if sort not in PROJECT_SORT or order not in ('asc', 'desc') or verified not in ('all', 'yes', 'no'):
            raise HTTPException(422, 'Unsupported project filter or sort')
        conditions, params = [], {}
        if q:
            conditions.append("(LOWER(p.domain) LIKE :q ESCAPE '\\' OR LOWER(p.name) LIKE :q ESCAPE '\\' OR LOWER(COALESCE(c.email,'')) LIKE :q ESCAPE '\\')")
            params['q'] = like(q.strip())
        if verified != 'all':
            conditions.append('p.verified_at IS ' + ('NOT NULL' if verified == 'yes' else 'NULL'))
        if owner:
            conditions.append('p.user_id=:owner')
            params['owner'] = owner
        where = ' WHERE ' + ' AND '.join(conditions) if conditions else ''
        total = db.execute(text(USAGE_CTE + 'SELECT COUNT(*)' + PROJECT_FROM + where), params).scalar_one()
        field = PROJECT_SORT[sort]
        params.update(limit=page_size, offset=(page - 1) * page_size)
        rows = db.execute(text(USAGE_CTE + 'SELECT ' + PROJECT_COLUMNS + PROJECT_FROM + where +
            f' ORDER BY CASE WHEN {field} IS NULL THEN 1 ELSE 0 END,{field} {order},p.id ASC LIMIT :limit OFFSET :offset'), params).mappings().all()
        return {'rows': [project_json(row) for row in rows], 'total': int(total), 'page': page, 'page_size': page_size}

    def identity_status(self, db):
        now = self.clock()
        local = int(db.execute(text('SELECT COUNT(*) FROM clerk_profiles WHERE deleted_at IS NULL')).scalar_one())
        state = db.execute(text("SELECT * FROM admin_identity_sync WHERE id='clerk'")).mappings().first()
        synced = aware(state['last_synced_at']) if state and state['last_synced_at'] else None
        total = state['clerk_total'] if state else None
        ready = bool(state and state['status'] == 'ready' and synced and total == local)
        fresh = bool(ready and synced >= now - timedelta(hours=1))
        status = 'ready' if fresh else 'stale' if synced else 'unavailable' if state and state['status'] == 'unavailable' else 'pending'
        return {'status': status, 'last_synced_at': iso(synced),
                'clerk_total': int(total) if total is not None else None,
                'local_total': local, 'error': state['error'] if state else None}

    def overview(self, db):
        now = self.clock()
        midnight = datetime.combine(now.date(), time.min, timezone.utc)
        identity = self.identity_status(db)
        fresh = identity['status'] == 'ready'
        total = identity['clerk_total']
        # Signup/registration counts are only claimed after a complete, fresh,
        # count-reconciled Clerk snapshot. Never substitute app-observed profiles.
        users = {'total': int(total) if fresh else None, 'new_today': None,
                 'new_7d': None, 'new_30d': None, 'active_7d': None}
        series = []
        if fresh:
            for field, since in (('new_today', midnight), ('new_7d', midnight - timedelta(days=6)),
                                 ('new_30d', midnight - timedelta(days=29))):
                users[field] = int(db.execute(text('''SELECT COUNT(*) FROM clerk_profiles
                    WHERE deleted_at IS NULL AND signup_at>=:since AND signup_at<:until'''),
                    {'since': since, 'until': now}).scalar_one())
            rows = db.execute(text('''SELECT substr(CAST(signup_at AS TEXT),1,10) AS day,COUNT(*) AS count
                FROM clerk_profiles WHERE deleted_at IS NULL AND signup_at>=:since AND signup_at<:until
                GROUP BY substr(CAST(signup_at AS TEXT),1,10)'''),
                {'since': midnight - timedelta(days=29), 'until': now}).mappings().all()
            indexed = {row['day']: int(row['count']) for row in rows}
            series = [{'date': (midnight - timedelta(days=29 - index)).date().isoformat(),
                       'count': indexed.get((midnight - timedelta(days=29 - index)).date().isoformat(), 0)} for index in range(30)]
        users['active_7d'] = int(db.execute(text('''SELECT COUNT(*) FROM clerk_profiles
            WHERE deleted_at IS NULL AND last_app_activity_at>=:since AND last_app_activity_at<=:until'''),
            {'since': now - timedelta(days=7), 'until': now}).scalar_one())
        return {'generated_at': iso(now), 'users': users,
                'projects_total': int(db.execute(text('SELECT COUNT(*) FROM projects')).scalar_one()),
                'retained_events_total': int(db.execute(text('SELECT COUNT(*) FROM events')).scalar_one()),
                'signup_series': series, 'identity_sync': identity}

    def system(self, db):
        db.execute(text('SELECT 1'))
        snapshot = self.system_snapshot()
        window = int(self.clock().timestamp()) // 60 * 60
        buckets = int(db.execute(text('SELECT COUNT(*) FROM rate_limits WHERE window_start>=:since'), {'since': window}).scalar_one())
        return {'database': {'status': 'connected'},
                'retention': {'enabled': bool(snapshot.get('retention_enabled', False)),
                    'interval_hours': snapshot.get('retention_interval_hours', 0),
                    'last_run_at': iso(snapshot.get('retention_last_run')),
                    'last_totals': snapshot.get('retention_last_totals'),
                    'scope': 'Current API instance only; this is not durable job history.'},
                'rate_limits': {'available': True, 'window_seconds': 60, 'observed_buckets': buckets,
                    'description': 'Request-counter buckets in the current minute, not blocked-request totals. Bucket identities are not exposed.'},
                'ingestion_errors': {'available': False,
                    'description': 'Historical ingestion errors are not persisted by this application.'},
                'notes': ['Failed retention jobs are recorded in server logs, not a queryable application history.',
                          'Accepted event totals reflect currently retained rows, not lifetime ingestion volume.',
                          'App activity is recorded prospectively from authenticated Zappa API requests.']}

    def install(self, app, session_user):
        async def require_admin(user=Depends(session_user)):
            return self.require_allowed(user)
        self.require_admin = require_admin
        router = APIRouter(prefix='/api/admin', dependencies=[Depends(require_admin)])

        def private(response):
            response.headers['Cache-Control'] = 'private, no-store'
            response.headers['Pragma'] = 'no-cache'

        @router.get('/access')
        async def access(response: Response, user=Depends(require_admin)):
            private(response)
            return {'id': user['id'], 'is_admin': True}

        @router.get('/overview')
        async def overview(response: Response):
            private(response)
            with self.engine.connect() as db:
                return self.overview(db)

        @router.get('/users')
        async def users(response: Response, q: str = Query('', max_length=200), method: str = Query('', max_length=64),
                        signup_from: date | None = None, signup_to: date | None = None,
                        active: str = Query('all', max_length=10), page: int = Query(1, ge=1, le=1_000_000),
                        page_size: int = Query(25, ge=1, le=100), sort: str = Query('signup_at', max_length=32),
                        order: str = Query('desc', max_length=4)):
            private(response)
            with self.engine.connect() as db:
                return self.users(db, q=q, method=method, signup_from=signup_from, signup_to=signup_to,
                    active=active, page=page, page_size=page_size, sort=sort, order=order)

        @router.get('/users/export.csv')
        async def export(q: str = Query('', max_length=200), method: str = Query('', max_length=64),
                         signup_from: date | None = None, signup_to: date | None = None,
                         active: str = Query('all', max_length=10), sort: str = Query('signup_at', max_length=32),
                         order: str = Query('desc', max_length=4)):
            with self.engine.connect() as db:
                data = self.users(db, q=q, method=method, signup_from=signup_from,
                    signup_to=signup_to, active=active, sort=sort, order=order, export=True)
            buffer = io.StringIO(newline='')
            buffer.write('\ufeff')
            writer = csv.writer(buffer)
            columns = ['id', 'name', 'email', 'signup_method', 'available_methods', 'signup_at',
                       'last_sign_in_at', 'last_app_activity_at', 'project_count', 'event_count']
            writer.writerow(columns)
            for row in data['rows']:
                writer.writerow([csv_cell(', '.join(row[key]) if key == 'available_methods' else row[key]) for key in columns])
            logging.getLogger('zappa.admin').info('Admin directory CSV exported; rows=%s', data['total'])
            return Response(buffer.getvalue(), media_type='text/csv; charset=utf-8', headers={
                'Content-Disposition': 'attachment; filename="zappa-users.csv"',
                'Cache-Control': 'private, no-store', 'Pragma': 'no-cache', 'X-Content-Type-Options': 'nosniff'})

        @router.get('/users/{user_id}')
        async def detail(user_id: str, response: Response, page: int = Query(1, ge=1, le=1_000_000),
                         page_size: int = Query(25, ge=1, le=100)):
            if len(user_id) > 255:
                raise HTTPException(404, 'User not found')
            private(response)
            with self.engine.connect() as db:
                row = db.execute(text(USAGE_CTE + 'SELECT ' + PROFILE_COLUMNS + USER_FROM +
                    ' WHERE c.clerk_id=:id AND c.deleted_at IS NULL'), {'id': user_id}).mappings().first()
                if not row:
                    raise HTTPException(404, 'User not found')
                projects = self.projects(db, owner=user_id, page=page, page_size=page_size)
                return {'user': user_json(row), 'projects': projects['rows'],
                        'projects_total': projects['total'], 'page': page, 'page_size': page_size,
                        'identity_sync': self.identity_status(db)}

        @router.get('/projects')
        async def projects(response: Response, q: str = Query('', max_length=200),
                           verified: str = Query('all', max_length=4), page: int = Query(1, ge=1, le=1_000_000),
                           page_size: int = Query(25, ge=1, le=100), sort: str = Query('event_count', max_length=32),
                           order: str = Query('desc', max_length=4)):
            private(response)
            with self.engine.connect() as db:
                return self.projects(db, q=q, verified=verified, page=page, page_size=page_size, sort=sort, order=order)

        @router.get('/system')
        async def system(response: Response):
            private(response)
            with self.engine.connect() as db:
                return self.system(db)

        app.include_router(router)
