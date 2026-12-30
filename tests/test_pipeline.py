"""Synchro de bout en bout avec de faux clients Google et un vrai Postgres."""
from datetime import datetime, timedelta, timezone

import psycopg
import pytest
from googleapiclient.errors import HttpError
from httplib2 import Response

from doctime import pipeline
from doctime import repository as repo
from tests.fakes import FakeActivity, FakeDirectory, FakeDrive, FakeReports

NOW = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)
FILES = [{"id": "folder", "name": "Clients", "mimeType": "application/vnd.google-apps.folder", "parents": ["drive"]},
         {"id": "f_nimbus", "name": "Nimbus Bedding", "mimeType": "application/vnd.google-apps.folder", "parents": ["folder"]},
         {"id": "doc1", "name": "Contrat cadre", "mimeType": "application/vnd.google-apps.document", "parents": ["f_nimbus"]}]


def audit(minute, name="edit", doc="doc1"):
    return {"actor": {"email": "tom@demo.com"}, "id": {"time": f"2026-12-24T10:{minute:02d}:00.000Z"},
            "events": [{"name": name, "parameters": [{"name": "doc_id", "value": doc}]}]}


ACTIVITY = [{"primaryActionDetail": {"edit": {}}, "timestamp": "2026-12-24T10:05:00Z",
             "actors": [{"user": {"knownUser": {"personName": "people/1"}}}], "targets": [{"driveItem": {"name": "items/doc1"}}]}]


def google(reports=None, activity=None):
    return pipeline.GoogleClients(drive=FakeDrive(FILES), directory=FakeDirectory([{"id": "1", "primaryEmail": "tom@demo.com"}]),
                                  reports=reports or FakeReports([[audit(0), audit(3)], [audit(6), audit(9, doc="ailleurs")]]),
                                  activity=activity or FakeActivity(ACTIVITY))


@pytest.fixture(autouse=True)
def drive_id(monkeypatch):
    monkeypatch.setenv("SHARED_DRIVE_ID", "drive")


def test_window_start():
    cursor = NOW - timedelta(hours=1)
    assert pipeline.window_start("admin_audit", None, NOW) == NOW - timedelta(days=30)
    assert pipeline.window_start("admin_audit", cursor, NOW) == cursor - timedelta(hours=6)
    assert pipeline.window_start("drive_activity", cursor, NOW) == cursor - timedelta(minutes=30)
    assert pipeline.window_start("admin_audit", cursor, NOW, days=0.5) == NOW - timedelta(hours=12)


def test_sync_is_idempotent_and_moves_the_cursor(pg_url):
    first = pipeline.sync(google=google(), url=pg_url)
    assert first["documents"] == 1
    assert first["admin_audit"]["read"] == 3        # 2 pages lues, le fichier hors drive est ignoré
    assert first["drive_activity"]["inserted"] == 1

    reports = FakeReports([[audit(0), audit(3)], [audit(6)]])
    second = pipeline.sync(google=google(reports=reports), url=pg_url)
    assert second["admin_audit"]["inserted"] == 0    # relu, mais rien de nouveau
    with psycopg.connect(pg_url) as conn:
        assert conn.execute("select count(*) from activity_events").fetchone()[0] == 4
        cursor = repo.get_cursor(conn, "admin_audit")
    assert cursor == datetime(2026, 12, 24, 10, 6, tzinfo=timezone.utc)
    # la 2e synchro repart du curseur moins la marge, pas de 30 jours en arrière
    assert reports.calls[0]["startTime"] == "2026-12-24T04:06:00Z"


def test_one_source_down_does_not_block_the_other(pg_url):
    down = HttpError(Response({"status": 503}), b"backend error")
    report = pipeline.sync(google=google(activity=FakeActivity([], error=down)), url=pg_url)
    assert report["admin_audit"]["inserted"] == 3
    assert "error" in report["drive_activity"]
    with psycopg.connect(pg_url) as conn:
        assert repo.get_cursor(conn, "drive_activity") is None  # n'a pas avancé : la prochaine synchro relira
        status = {r["source"]: r["last_status"] for r in repo.sync_status(conn)}
    assert status == {"admin_audit": "ok", "drive_activity": "error"}


def test_recompute_writes_sessions(pg_url):
    pipeline.sync(google=google(), url=pg_url)
    counts = pipeline.recompute(url=pg_url)
    assert counts == {"real": 1}  # 4 actions espacées de 3 à 5 min sur le même document : une seule session
