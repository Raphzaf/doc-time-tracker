"""Toutes les requêtes SQL du projet, au même endroit.

Le dashboard, l'API et la pipeline passent par ici : si le schéma change, il n'y a qu'un fichier à reprendre.
Les fonctions prennent une connexion ouverte : c'est l'appelant qui décide de la transaction.
"""
from collections.abc import Iterable
from datetime import datetime
from typing import Any

import pandas as pd
import psycopg
from psycopg.types.json import Jsonb

from doctime.ingest import RawEvent

EVENTS_SQL = """select case when source = 'synthetic' then 'synthetic' else 'real' end as dataset,
                       actor_email, file_id, event_type, occurred_at
                from activity_events"""
RECENT_FILTER = " where source <> 'synthetic' and occurred_at >= now() - make_interval(days => %s)"

SMALL_SQL = {
    "docs": """select d.file_id, d.name as document, d.web_url, d.mime_type, d.attribution, c.name as client, c.monthly_fee
               from documents d left join clients c on c.id = d.client_id""",
    "people": "select email as actor_email, full_name as person, role, loaded_hourly_cost as hourly_cost from people",
    "fresh": """select source, count(*) as n, max(occurred_at) as last_event, (select max(synced_at) from documents) as synced
                from activity_events where source <> 'synthetic' group by source""",
    "truth": "select dataset, actor_email, file_id, started_at, ended_at from ground_truth_sessions",
}


def fetch_frame(conn: psycopg.Connection, sql: str, params: tuple[Any, ...] | None = None) -> pd.DataFrame:
    cur = conn.execute(sql, params)
    return pd.DataFrame(cur.fetchall(), columns=[d.name for d in cur.description or []])


def load_tables(conn: psycopg.Connection) -> dict[str, pd.DataFrame]:
    """Les petites tables : documents, personnes, vérité terrain, fraîcheur des sources."""
    return {name: fetch_frame(conn, sql) for name, sql in SMALL_SQL.items()}


def load_events(conn: psycopg.Connection, recent_days: int | None = None) -> pd.DataFrame:
    """Tous les événements, ou seulement l'activité réelle des `recent_days` derniers jours."""
    if recent_days is None:
        return fetch_frame(conn, EVENTS_SQL)
    return fetch_frame(conn, EVENTS_SQL + RECENT_FILTER, (recent_days,))


# ------------------------------------------------------------------ écriture (pipeline)
def upsert_documents(conn: psycopg.Connection, docs: list[dict]) -> None:
    clients: dict[str, int] = dict(conn.execute("select name, id from clients").fetchall())
    with conn.cursor() as cur:  # un seul envoi groupé : rapide même avec une base éloignée
        cur.executemany(
            """insert into documents (file_id, name, mime_type, folder_path, client_id, attribution, web_url, created_at, synced_at)
               values (%s, %s, %s, %s, %s, %s, %s, %s, now())
               on conflict (file_id) do update set name = excluded.name, folder_path = excluded.folder_path,
               client_id = excluded.client_id, attribution = excluded.attribution, web_url = excluded.web_url, synced_at = now()""",
            [(d["file_id"], d["name"], d["mime_type"], d["folder_path"], clients.get(d["client"]), d["attribution"],
              d["web_url"], d["created_at"]) for d in docs],
        )


def insert_events(conn: psycopg.Connection, events: Iterable[RawEvent]) -> int:
    """Insère les événements, ignore ceux déjà en base. Retourne le nombre de lignes vraiment nouvelles."""
    rows = [(e.source, e.file_id, e.actor_email, e.event_type, e.occurred_at, Jsonb(e.raw)) for e in events]
    if not rows:
        return 0
    with conn.cursor() as cur:
        cur.executemany(
            """insert into activity_events (source, file_id, actor_email, event_type, occurred_at, raw)
               values (%s, %s, %s, %s, %s, %s) on conflict do nothing""",
            rows,
        )
        return max(cur.rowcount, 0)


def get_cursor(conn: psycopg.Connection, source: str) -> datetime | None:
    row = conn.execute("select last_event_at from sync_state where source = %s", (source,)).fetchone()
    return row[0] if row else None


def save_success(conn: psycopg.Connection, source: str, last_event_at: datetime | None, events_read: int) -> None:
    """Le curseur ne recule jamais : greatest() garde la date la plus récente."""
    conn.execute(
        """insert into sync_state (source, last_event_at, last_run_at, last_status, last_error, events_read)
           values (%s, %s, now(), 'ok', null, %s)
           on conflict (source) do update set
             last_event_at = greatest(sync_state.last_event_at, excluded.last_event_at),
             last_run_at = now(), last_status = 'ok', last_error = null, events_read = excluded.events_read""",
        (source, last_event_at, events_read),
    )


def save_failure(conn: psycopg.Connection, source: str, error: str) -> None:
    conn.execute(
        """insert into sync_state (source, last_run_at, last_status, last_error)
           values (%s, now(), 'error', %s)
           on conflict (source) do update set last_run_at = now(), last_status = 'error', last_error = excluded.last_error""",
        (source, error[:500]),
    )


def sync_status(conn: psycopg.Connection) -> list[dict]:
    cur = conn.execute("select source, last_event_at, last_run_at, last_status, last_error, events_read from sync_state order by source")
    cols = [d.name for d in cur.description or []]
    return [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]


def replace_sessions(conn: psycopg.Connection, sessions: pd.DataFrame, algo_version: str) -> None:
    conn.execute("delete from work_sessions")
    with conn.cursor() as cur:
        cur.executemany(
            """insert into work_sessions (actor_email, file_id, started_at, ended_at, minutes, event_count,
               has_edit, confidence, algo_version, dataset) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            [(r.actor_email, r.file_id, r.started_at, r.ended_at, r.minutes, int(r.event_count), bool(r.edit_count > 0),
              r.confidence, algo_version, r.dataset) for r in sessions.itertuples()],
        )
