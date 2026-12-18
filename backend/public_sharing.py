"""Every public read rechecks the owner's persisted sharing permissions."""
import json
import os
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import uuid4

import jwt
from fastapi import Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import JSON, bindparam, text

Permission = Literal['visitors', 'pageviews', 'realtime', 'history', 'comparison']
DEFAULT_PERMISSIONS = ['visitors', 'pageviews', 'history', 'comparison']
REFRESH_SECONDS = 15


def issue(secret, project_id, owner_id, share_id):
    if len(secret) < 32:
        raise ValueError('Public sharing is not configured')
    return jwt.encode({'sub': project_id, 'owner': owner_id, 'sid': share_id,
                       'aud': 'zappa-insights'}, secret, algorithm='HS256')


def verify(secret, token):
    if len(secret) < 32:
        raise ValueError('Public sharing is not configured')
    claims = jwt.decode(token, secret, algorithms=['HS256'], audience='zappa-insights',
                        options={'require': ['sub', 'owner', 'sid']})
    if any(not isinstance(claims[key], str) or not claims[key] for key in ('sub', 'owner', 'sid')):
        raise ValueError('Invalid public link')
    return claims


class SharingInput(BaseModel):
    enabled: bool
    permissions: list[Permission] = Field(max_length=5)

    @model_validator(mode='after')
    def validate_permissions(self):
        if len(set(self.permissions)) != len(self.permissions):
            raise ValueError('Permissions must be unique')
        if self.enabled and not set(self.permissions) & {'visitors', 'pageviews', 'realtime'}:
            raise ValueError('Choose at least one metric to publish')
        if set(self.permissions) & {'history', 'comparison'} and not set(self.permissions) & {'visitors', 'pageviews'}:
            raise ValueError('Trends and comparisons require visitors or page views')
        return self


class PublicSharing:
    def __init__(self, engine, limiter, secret=None):
        self.engine, self.limiter = engine, limiter
        self.secret = secret if secret is not None else lambda: os.getenv('SHARE_CARD_SECRET', '')

    def settings(self, project_id, user_id, row):
        if not row or row['owner_id'] != user_id:
            return {'enabled': False, 'permissions': DEFAULT_PERMISSIONS, 'token': None, 'updated_at': None}
        permissions = json.loads(row['permissions']) if isinstance(row['permissions'], str) else row['permissions']
        return {'enabled': bool(row['enabled']), 'permissions': permissions,
                'token': issue(self.secret(), project_id, user_id, row['share_id']) if row['enabled'] else None,
                'updated_at': row['updated_at']}

    def authorize(self, db, token):
        try:
            claims = verify(self.secret(), token)
        except (ValueError, jwt.PyJWTError):
            raise HTTPException(404, 'Public analytics are private or this link is no longer valid')
        row = db.execute(text('''SELECT s.permissions FROM project_public_sharing s
            JOIN projects p ON p.id=s.project_id
            JOIN clerk_profiles c ON c.clerk_id=p.user_id
            WHERE s.project_id=:project AND s.owner_id=:owner AND s.share_id=:share
            AND s.enabled=TRUE AND p.user_id=s.owner_id AND c.deleted_at IS NULL'''),
            {'project': claims['sub'], 'owner': claims['owner'], 'share': claims['sid']}).mappings().first()
        if not row:
            raise HTTPException(404, 'Public analytics are private or this link is no longer valid')
        permissions = json.loads(row['permissions']) if isinstance(row['permissions'], str) else row['permissions']
        return claims['sub'], permissions

    def report(self, db, project_id, permissions, days):
        generated = datetime.now(timezone.utc)
        end = generated.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
        start = end - timedelta(days=days)
        metrics = [key for key in ('visitors', 'pageviews') if key in permissions]
        columns = {'visitors': 'COUNT(DISTINCT visitor_id)',
                   'pageviews': "SUM(CASE WHEN name='pageview' THEN 1 ELSE 0 END)"}
        selected = ', '.join(f'{columns[key]} AS {key}' for key in metrics)
        def params(since, until):
            return {'id': project_id, 'since': since.isoformat(), 'until': until.isoformat()}
        def totals(since, until):
            if not metrics:
                return {}
            row = db.execute(text(f'SELECT {selected} FROM events WHERE project_id=:id AND occurred_at>=:since AND occurred_at<:until'), params(since, until)).mappings().one()
            return {key: int(row[key] or 0) for key in metrics}
        result = {'permissions': permissions, 'metrics': totals(start, end),
                  'days': days, 'timezone': 'UTC', 'generated_at': generated.isoformat(),
                  'refresh_interval_seconds': REFRESH_SECONDS}
        if 'comparison' in permissions:
            result['previous'] = totals(start - timedelta(days=days), start)
        if 'history' in permissions and metrics:
            rows = db.execute(text(f'SELECT substr(occurred_at,1,10) AS day, {selected} FROM events WHERE project_id=:id AND occurred_at>=:since AND occurred_at<:until GROUP BY substr(occurred_at,1,10) ORDER BY day'), params(start, end)).mappings().all()
            indexed = {row['day']: row for row in rows}
            result['series'] = []
            for offset in range(days):
                day = (start + timedelta(days=offset)).date().isoformat()
                result['series'].append({'date': day, **{key: int(indexed.get(day, {}).get(key) or 0) for key in metrics}})
        if 'realtime' in permissions:
            count = db.execute(text('SELECT COUNT(DISTINCT visitor_id) FROM events WHERE project_id=:id AND occurred_at>=:since AND occurred_at<:until'), params(generated - timedelta(minutes=5), generated)).scalar_one()
            result['realtime'] = {'active_visitors': int(count or 0), 'window_seconds': 300}
        return result

    def install(self, app, session_user, owned):
        @app.get('/api/projects/{project_id}/public-sharing')
        async def get_sharing(project_id: str, response: Response, user=Depends(session_user)):
            response.headers['Cache-Control'] = 'private, no-store'
            with self.engine.connect() as db:
                owned(db, project_id, user['id'])
                row = db.execute(text('SELECT * FROM project_public_sharing WHERE project_id=:id'), {'id': project_id}).mappings().first()
                return self.settings(project_id, user['id'], row)

        @app.patch('/api/projects/{project_id}/public-sharing')
        async def save_sharing(project_id: str, data: SharingInput, response: Response, user=Depends(session_user)):
            response.headers['Cache-Control'] = 'private, no-store'
            if data.enabled and len(self.secret()) < 32:
                raise HTTPException(503, 'Public sharing is not configured')
            if not self.limiter.consume('sharing-settings:' + user['id'], 60):
                raise HTTPException(429, 'Please retry shortly')
            with self.engine.begin() as db:
                owned(db, project_id, user['id'])
                db.execute(text('UPDATE projects SET id=id WHERE id=:id'), {'id': project_id})
                old = db.execute(text('SELECT * FROM project_public_sharing WHERE project_id=:id'), {'id': project_id}).mappings().first()
                same_owner = old and old['owner_id'] == user['id']
                share_id = old['share_id'] if same_owner and old['enabled'] and data.enabled else str(uuid4())
                values = {'project': project_id, 'owner': user['id'], 'share': share_id,
                          'enabled': data.enabled, 'permissions': data.permissions, 'at': datetime.now(timezone.utc)}
                db.execute(text('''INSERT INTO project_public_sharing (project_id,owner_id,share_id,enabled,permissions,updated_at)
                    VALUES (:project,:owner,:share,:enabled,:permissions,:at)
                    ON CONFLICT (project_id) DO UPDATE SET owner_id=:owner,share_id=:share,
                    enabled=:enabled,permissions=:permissions,updated_at=:at''').bindparams(bindparam('permissions', type_=JSON)), values)
                row = db.execute(text('SELECT * FROM project_public_sharing WHERE project_id=:id'), {'id': project_id}).mappings().one()
                return self.settings(project_id, user['id'], row)

        @app.post('/api/projects/{project_id}/share-card')
        async def legacy_share_card(project_id: str, user=Depends(session_user)):
            with self.engine.connect() as db:
                owned(db, project_id, user['id'])
            raise HTTPException(410, 'Manage public analytics in the project sharing settings')

        @app.get('/api/public/insights')
        async def public_insights(response: Response, token: str = Query(max_length=2048), days: int = 7):
            response.headers['Cache-Control'] = 'no-store'
            if days not in (7, 30, 90):
                raise HTTPException(422, 'Unsupported date range')
            with self.engine.connect() as db:
                project_id, permissions = self.authorize(db, token)
                if not self.limiter.consume('public-insights:' + project_id, 240):
                    raise HTTPException(429, 'Please retry shortly', headers={'Retry-After': '60'})
                return self.report(db, project_id, permissions, days)
