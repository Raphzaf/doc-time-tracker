"""Migrations et requêtes contre un vrai Postgres (sautés sans TEST_DATABASE_URL)."""
from datetime import datetime, timezone

import psycopg

from doctime import repository as repo
from doctime.ingest import RawEvent
from doctime.migrate import migrate

EV = RawEvent("admin_audit", "doc1", "lea@demo.com", "edit", "2026-12-23T10:00:00Z", {"event": "edit"})


def test_migrations_are_idempotent(pg_url):
    assert migrate(pg_url) == []  # déjà appliquées par la fixture : rien à refaire
    with psycopg.connect(pg_url) as conn:
        names = [r[0] for r in conn.execute("select name from schema_migrations order by name")]
    assert names == ["001_schema.sql", "002_sync_state.sql"]


def test_insert_events_ignores_duplicates(pg_url):
    with psycopg.connect(pg_url, autocommit=True) as conn:
        assert repo.insert_events(conn, [EV, EV._replace(event_type="view")]) == 2
        assert repo.insert_events(conn, [EV]) == 0  # même source, fichier, personne, type, date : déjà là
        assert conn.execute("select count(*) from activity_events").fetchone()[0] == 2


def test_cursor_never_moves_back_and_survives_failures(pg_url):
    t1 = datetime(2026, 12, 23, 10, tzinfo=timezone.utc)
    t2 = datetime(2026, 12, 24, 10, tzinfo=timezone.utc)
    with psycopg.connect(pg_url, autocommit=True) as conn:
        repo.save_success(conn, "admin_audit", t2, 5)
        repo.save_success(conn, "admin_audit", t1, 1)       # lecture plus ancienne : le curseur reste à t2
        repo.save_success(conn, "admin_audit", None, 0)     # aucune activité : pareil
        repo.save_failure(conn, "admin_audit", "503 backend error")
        assert repo.get_cursor(conn, "admin_audit") == t2
        status = repo.sync_status(conn)[0]
    assert status["last_status"] == "error" and status["last_error"] == "503 backend error"


def test_load_events_recent_only_skips_synthetic_and_old(pg_url):
    now = datetime.now(timezone.utc)
    with psycopg.connect(pg_url, autocommit=True) as conn:
        repo.insert_events(conn, [
            EV._replace(occurred_at=now.isoformat()),
            EV._replace(source="synthetic", occurred_at=now.isoformat()),
            EV._replace(occurred_at="2020-01-01T00:00:00Z"),
        ])
        assert len(repo.load_events(conn)) == 3
        recent = repo.load_events(conn, recent_days=3)
    assert len(recent) == 1 and recent["dataset"].iloc[0] == "real"
