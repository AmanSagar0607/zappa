"""Scoped, expiring credentials for explicitly published aggregate traffic cards."""
import jwt


def issue(secret, project_id, owner_id, timestamp):
    if len(secret) < 32:
        raise ValueError('Configure SHARE_CARD_SECRET with at least 32 characters')
    return jwt.encode({'sub': project_id, 'owner': owner_id, 'aud': 'zappa-insights',
                       'iat': timestamp, 'exp': timestamp + 30 * 86400}, secret, algorithm='HS256')


def verify(secret, token):
    if len(secret) < 32:
        raise ValueError('Sharing is not configured')
    return jwt.decode(token, secret, algorithms=['HS256'], audience='zappa-insights',
                      options={'require': ['sub', 'owner', 'exp', 'iat']})
