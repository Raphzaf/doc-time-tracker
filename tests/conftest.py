"""Fixtures partagées.

Les tests qui ont besoin de Postgres utilisent TEST_DATABASE_URL (un Postgres jetable : Docker en local,
service Postgres dans la CI). Sans cette variable, ils sont sautés : `pytest` passe toujours sur un poste sans base.
"""
import os

import psycopg
import pytest

from doctime.migrate import migrate


@pytest.fixture
def pg_url():
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL non défini")
    with psycopg.connect(url, autocommit=True) as conn:  # base vierge à chaque test
        conn.execute("drop schema public cascade; create schema public")
    migrate(url)
    return url
