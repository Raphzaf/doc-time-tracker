"""Connexion PostgreSQL (Supabase en vrai, un Postgres local en Docker ou en CI)."""
from collections.abc import Iterator
from contextlib import contextmanager

import psycopg

from doctime.config import database_url


def connect(url: str | None = None, autocommit: bool = False) -> psycopg.Connection:
    # prepare_threshold=None : le pooler Supabase (mode transaction) ne supporte pas les requêtes préparées.
    # connect_timeout court : si la base ne répond pas, le dashboard passe vite sur l'instantané local.
    return psycopg.connect(url or database_url(), prepare_threshold=None, connect_timeout=10, autocommit=autocommit)


@contextmanager
def transaction(url: str | None = None) -> Iterator[psycopg.Connection]:
    """Tout passe ou rien ne passe : commit à la sortie, rollback si une exception remonte."""
    with connect(url) as conn, conn.transaction():
        yield conn
