"""Applique les fichiers migrations/*.sql pas encore passés, dans l'ordre.

Usage : python -m doctime.migrate

Volontairement simple : pas d'Alembic, pas d'ORM. Une table schema_migrations garde le nom
des fichiers appliqués, chaque fichier passe dans sa propre transaction.
"""
import logging
from pathlib import Path

import psycopg

from doctime.config import ROOT
from doctime.db import connect

log = logging.getLogger(__name__)
MIGRATIONS = ROOT / "migrations"


def pending(conn: psycopg.Connection, folder: Path = MIGRATIONS) -> list[Path]:
    conn.execute("create table if not exists schema_migrations (name text primary key, applied_at timestamptz not null default now())")
    done = {r[0] for r in conn.execute("select name from schema_migrations").fetchall()}
    return [p for p in sorted(folder.glob("*.sql")) if p.name not in done]


def migrate(url: str | None = None, folder: Path = MIGRATIONS) -> list[str]:
    applied = []
    with connect(url, autocommit=True) as conn:
        for path in pending(conn, folder):
            with conn.transaction():
                conn.execute(path.read_text(encoding="utf-8"))
                conn.execute("insert into schema_migrations (name) values (%s)", (path.name,))
            log.info("migration appliquée : %s", path.name)
            applied.append(path.name)
    return applied


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    names = migrate()
    print("\n".join(names) if names else "base déjà à jour")
