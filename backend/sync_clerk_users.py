"""Backfill/reconcile the complete Clerk directory: python sync_clerk_users.py.

Run migrations first. This command writes only account directory metadata; it
does not import or expose customer visitor data. Credentials are never printed.
"""
import json
import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine

from admin_identity import ClerkDirectory, synchronize


def main():
    load_dotenv(Path(__file__).with_name('.env'))
    url = os.getenv('DATABASE_URL', '')
    if not url.startswith(('postgresql://', 'postgresql+')):
        raise SystemExit('Configure the existing PostgreSQL DATABASE_URL and run migrations first.')
    if url.startswith('postgresql://'):
        url = 'postgresql+psycopg://' + url[len('postgresql://'):]
    engine = create_engine(url, pool_pre_ping=True)
    try:
        with ClerkDirectory() as directory:
            result = synchronize(engine, directory)
        print(json.dumps(result))
    except Exception:
        raise SystemExit('Clerk directory synchronization failed. Verify server credentials, migrations, and retry.') from None
    finally:
        engine.dispose()


if __name__ == '__main__':
    main()
