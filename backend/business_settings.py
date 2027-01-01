"""Public business identity, controlled only by platform administrators."""
import html
import re
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import Column, MetaData, String, Table, Text, text

DEFAULTS = {'brand_name':'Zappa','legal_operator':'Aman Sagar','postal_address':'','privacy_email':'hello@zappa.in','support_email':'support@zappa.in'}
metadata = MetaData()
business_table = Table('platform_business_settings', metadata, Column('id',String(20),primary_key=True),
    Column('brand_name',String(100),nullable=False),Column('legal_operator',String(200),nullable=False),
    Column('postal_address',Text,nullable=False),Column('privacy_email',String(254),nullable=False),Column('support_email',String(254),nullable=False))


def valid_address(value):
    value=value.strip()
    return len(value)>=20 and len(value.split())>=3 and not re.search(r'(?i)\b(pending|placeholder|tbd|unknown|example|not provided)\b|\[|\]',value)


class BusinessInput(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    brand_name: str=Field(min_length=1,max_length=100)
    legal_operator: str=Field(min_length=1,max_length=200)
    postal_address: str=Field(max_length=1000)
    privacy_email: str=Field(min_length=3,max_length=254)
    support_email: str=Field(min_length=3,max_length=254)

    @field_validator('*')
    @classmethod
    def clean(cls,value,info):
        value=value.strip()
        if any(ord(c)<32 and not (info.field_name=='postal_address' and c=='\n') for c in value): raise ValueError('Control characters are not allowed')
        if info.field_name=='postal_address':
            if value and not valid_address(value): raise ValueError('Enter a complete real mailing address, or leave it blank')
        elif not value: raise ValueError('This field is required')
        if info.field_name.endswith('_email'):
            if not re.fullmatch(r'[^@\s<>]{1,64}@[^@\s<>]+\.[^@\s<>]{2,63}',value): raise ValueError('Enter a valid email address')
            value=value.lower()
        return value


def read(db):
    row=db.execute(text("SELECT brand_name,legal_operator,postal_address,privacy_email,support_email FROM platform_business_settings WHERE id='public'")).mappings().first()
    return dict(row) if row else dict(DEFAULTS)


def footer(business=None, unsubscribe=None):
    b=business or DEFAULTS
    year=datetime.now(timezone.utc).year
    address=b['postal_address'].strip()
    address=address if valid_address(address) else ''
    lines=[b['brand_name'],'Privacy-first website and product analytics.','You received this email because you joined the Zappa waitlist.',f"© {year} {b['brand_name']}. All rights reserved.",f"Independently developed and operated by {b['legal_operator']}."]
    if address: lines.append(address)
    lines.append('Privacy enquiries: '+b['privacy_email'])
    plain='\n'.join(lines)+'\n\n'+(('Unsubscribe: '+unsubscribe+'\n') if unsubscribe else '')+'Privacy Policy: https://www.zappa.in/privacy'
    content='<br>'.join(html.escape(line).replace('\n','<br>') for line in lines)
    links=(f'<a href="{html.escape(unsubscribe,quote=True)}" style="color:inherit">Unsubscribe</a> · ' if unsubscribe else '')+'<a href="https://www.zappa.in/privacy" style="color:inherit">Privacy Policy</a>'
    markup=f'<div style="max-width:496px;margin:24px auto;padding:0 24px 24px;color:#65615b;font:12px/1.8 Arial,sans-serif;text-align:center">{content}<br><br>{links}</div>'
    return markup,plain


def install(app,engine,require_admin):
    @app.get('/api/business-info')
    async def public_business(response:Response):
        response.headers['Cache-Control']='no-store'
        with engine.connect() as db: return read(db)

    router=APIRouter(prefix='/api/admin/launch/business',dependencies=[Depends(require_admin)])
    @router.get('')
    async def get_business(response:Response):
        response.headers['Cache-Control']='private, no-store'
        with engine.connect() as db: return read(db)

    @router.patch('')
    async def update_business(data:BusinessInput,response:Response):
        response.headers['Cache-Control']='private, no-store'
        values=data.model_dump()
        with engine.begin() as db:
            db.execute(text('''INSERT INTO platform_business_settings(id,brand_name,legal_operator,postal_address,privacy_email,support_email)
                VALUES ('public',:brand_name,:legal_operator,:postal_address,:privacy_email,:support_email)
                ON CONFLICT(id) DO UPDATE SET brand_name=:brand_name,legal_operator=:legal_operator,postal_address=:postal_address,privacy_email=:privacy_email,support_email=:support_email'''),values)
        return values
    app.include_router(router)
