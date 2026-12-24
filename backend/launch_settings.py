"""Owner-controlled public launch mode; customer authentication stays independent."""
from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, StrictBool
from sqlalchemy import text


class LaunchSettingsInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    waitlist_enabled: StrictBool


def install(app, engine, require_admin):
    def private(response):
        response.headers['Cache-Control'] = 'private, no-store'

    @app.get('/api/launch-mode')
    async def public_mode(response: Response):
        response.headers['Cache-Control'] = 'no-store'
        with engine.connect() as db:
            enabled = db.execute(text("SELECT waitlist_enabled FROM platform_launch_settings WHERE id='public'")).scalar_one()
        return {'waitlist_enabled': bool(enabled)}

    router = APIRouter(prefix='/api/admin/launch', dependencies=[Depends(require_admin)])

    @router.get('/settings')
    async def settings(response: Response):
        private(response)
        with engine.connect() as db:
            row = db.execute(text("SELECT waitlist_enabled,updated_at FROM platform_launch_settings WHERE id='public'")).mappings().one()
        return {'waitlist_enabled': bool(row['waitlist_enabled']), 'updated_at': row['updated_at']}

    @router.patch('/settings')
    async def update_settings(data: LaunchSettingsInput, response: Response):
        private(response)
        with engine.begin() as db:
            db.execute(text("UPDATE platform_launch_settings SET waitlist_enabled=:enabled,updated_at=CURRENT_TIMESTAMP WHERE id='public'"), {'enabled': data.waitlist_enabled})
        return {'waitlist_enabled': data.waitlist_enabled}

    @router.get('/waitlist')
    async def submissions(response: Response, page: int = Query(1, ge=1, le=1000000), page_size: int = Query(25, ge=1, le=100)):
        private(response)
        with engine.connect() as db:
            total = db.execute(text('SELECT COUNT(*) FROM waitlist_signups')).scalar_one()
            rows = db.execute(text('SELECT email,consented_at FROM waitlist_signups ORDER BY consented_at DESC,email LIMIT :limit OFFSET :offset'), {'limit': page_size, 'offset': (page-1)*page_size}).mappings().all()
        return {'rows': [dict(row) for row in rows], 'total': total, 'page': page, 'page_size': page_size}

    app.include_router(router)
