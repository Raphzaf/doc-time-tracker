"""Pipeline : Google -> base -> sessions.

Usage :
  python -m doctime.pipeline              # synchro incrémentale (depuis le dernier curseur) puis recalcul
  python -m doctime.pipeline --days 7     # relit une fenêtre fixe de 7 jours, sans tenir compte du curseur
  python -m doctime.pipeline --no-fetch   # recalcule seulement les sessions

Chaque source a son curseur (table sync_state) et sa propre transaction :
si Drive Activity tombe, le journal d'audit est quand même enregistré, et le curseur
de la source en panne ne bouge pas, donc la prochaine synchro reprend au bon endroit.
"""
import argparse
import logging
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import pandas as pd

from doctime import repository as repo
from doctime.analytics import compute_sessions
from doctime.config import ADMIN_EMAIL, ALGO_VERSION, DEFAULT_GAP_MIN, DEFAULT_TAIL_MIN, shared_drive_id
from doctime.db import connect
from doctime.ingest import RawEvent, fetch_admin_audit, fetch_drive_activity, list_documents, people_directory

log = logging.getLogger(__name__)

FIRST_RUN_DAYS = 30
# On repart un peu avant le dernier événement vu : le journal d'audit peut arriver avec des heures
# de retard, Drive Activity quelques minutes. Les doublons sont absorbés par la contrainte unique.
OVERLAP = {"admin_audit": timedelta(hours=6), "drive_activity": timedelta(minutes=30)}


@dataclass
class GoogleClients:
    drive: object
    reports: object
    directory: object
    activity: object

    @classmethod
    def from_admin(cls) -> "GoogleClients":
        from googleapiclient.discovery import build

        from doctime.google_auth import get_credentials
        creds = get_credentials(ADMIN_EMAIL)
        return cls(drive=build("drive", "v3", credentials=creds), reports=build("admin", "reports_v1", credentials=creds),
                   directory=build("admin", "directory_v1", credentials=creds),
                   activity=build("driveactivity", "v2", credentials=creds))


def window_start(source: str, cursor: datetime | None, now: datetime, days: float | None = None) -> datetime:
    """D'où relire : fenêtre fixe si `days`, sinon curseur moins la marge, sinon les 30 derniers jours."""
    if days is not None:
        return now - timedelta(days=days)
    if cursor is None:
        return now - timedelta(days=FIRST_RUN_DAYS)
    return cursor - OVERLAP[source]


def _latest(events: list[RawEvent]) -> datetime | None:
    if not events:
        return None
    return max(pd.Timestamp(e.occurred_at).to_pydatetime() for e in events)


def sync(days: float | None = None, google: GoogleClients | None = None, url: str | None = None) -> dict:
    """Synchronise documents et événements. Retourne, par source, ce qui a été lu et inséré."""
    google = google or GoogleClients.from_admin()
    drive_id = shared_drive_id()
    now = datetime.now(timezone.utc)

    docs = list_documents(google.drive, drive_id)
    known = {d["file_id"] for d in docs}
    report: dict = {"documents": len(docs)}

    # autocommit : chaque bloc conn.transaction() ci-dessous est une vraie transaction, indépendante des autres
    with connect(url, autocommit=True) as conn:
        with conn.transaction():
            repo.upsert_documents(conn, docs)
        log.info("%s documents synchronisés", len(docs))

        people: dict[str, str] | None = None

        def activity_events(since: datetime) -> Iterator[RawEvent]:
            nonlocal people
            people = people if people is not None else people_directory(google.directory)
            return fetch_drive_activity(google.activity, people, drive_id, since, known)

        sources: dict[str, Callable[[datetime], Iterator[RawEvent]]] = {
            "admin_audit": lambda since: fetch_admin_audit(google.reports, since, known),
            "drive_activity": activity_events,
        }
        for source, fetch in sources.items():
            since = window_start(source, repo.get_cursor(conn, source), now, days)
            try:
                events = list(fetch(since))
                with conn.transaction():
                    inserted = repo.insert_events(conn, events)
                    repo.save_success(conn, source, _latest(events), len(events))
                report[source] = {"since": since.isoformat(), "read": len(events), "inserted": inserted}
                log.info("%s : %s événements lus depuis %s, %s nouveaux", source, len(events), since.isoformat(), inserted)
            except Exception as exc:  # une source en panne ne bloque pas l'autre
                with conn.transaction():
                    repo.save_failure(conn, source, str(exc))
                report[source] = {"since": since.isoformat(), "error": str(exc)}
                log.warning("%s indisponible : %s", source, exc)
    return report


def recompute(url: str | None = None) -> dict[str, int]:
    """Recalcule les sessions avec les réglages par défaut et remplace la table (le dashboard, lui, recalcule en direct)."""
    with connect(url, autocommit=True) as conn:
        events = repo.load_events(conn)
        events["occurred_at"] = pd.to_datetime(events["occurred_at"], utc=True)
        sessions = compute_sessions(events, DEFAULT_GAP_MIN, DEFAULT_TAIL_MIN)
        with conn.transaction():
            repo.replace_sessions(conn, sessions, ALGO_VERSION)
    counts = {str(ds): int(n) for ds, n in sessions.groupby("dataset").size().items()} if len(sessions) else {}
    for ds, n in counts.items():
        log.info("%s : %s événements -> %s sessions", ds, int((events["dataset"] == ds).sum()), n)
    return counts


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    p = argparse.ArgumentParser()
    p.add_argument("--days", type=float, default=None, help="fenêtre fixe, ignore le curseur")
    p.add_argument("--no-fetch", action="store_true")
    a = p.parse_args()
    if not a.no_fetch:
        sync(a.days)
    recompute()
