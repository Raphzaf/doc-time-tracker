"""Historique simulé de 3 semaines, clairement marqué source = 'synthetic'.

On ne peut pas antidater de vraies actions Google : cet historique sert à avoir assez de recul
pour la démo. Il enregistre aussi la vérité terrain (les vraies sessions simulées), pour mesurer
la précision de l'algorithme. Le dashboard permet de l'afficher ou non.

Comportements simulés : sessions de rédaction (modifications fréquentes), sessions de lecture
(consultations espacées), pauses courtes (café, message) et longues (réunion, mails).
Usage : python -m scripts.seed_synthetic
Sans data/files.json (pas de drive Google, par exemple en Docker), il crée des documents fictifs
avec les mêmes clients et la même équipe : le dashboard et l'API tournent sans compte Google.
"""
import json
import random
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from doctime.config import ASSIGNMENTS, CLIENTS, FILES_MAP, INTERNAL_FILES, INTERNAL_LABEL, MIME, TEAM, TIMEZONE
from doctime.db import connect

TZ = ZoneInfo(TIMEZONE)


def workdays(n: int) -> list[date]:
    d, out = date.today() - timedelta(days=1), []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return sorted(out)


def simulate(files: list[dict], days: int = 15, seed: int = 42):
    rng = random.Random(seed)
    events, truth = [], []
    for email in TEAM:
        weights = ASSIGNMENTS[email]
        clients = list(weights)
        for day in workdays(days):
            t = datetime.combine(day, time(9, rng.randint(0, 40)), TZ)
            end_of_day = datetime.combine(day, time(18, rng.randint(0, 45)), TZ)
            lunch_done = False
            while t < end_of_day:
                if not lunch_done and t.hour >= 12:
                    t += timedelta(minutes=rng.randint(45, 75))
                    lunch_done = True
                    continue
                client = rng.choices(clients, weights=[weights[c] for c in clients])[0]
                f = rng.choice([x for x in files if x["client"] == client])
                reading = rng.random() < 0.15
                start = t
                session_end = t + timedelta(minutes=rng.randint(10, 30) if reading else rng.randint(10, 75))
                events.append((f["file_id"], email, "view", t))
                while True:
                    step = rng.uniform(4, 12) if reading else rng.uniform(1, 6)
                    if t + timedelta(minutes=step) > session_end:
                        break
                    t += timedelta(minutes=step)
                    kind = "view" if reading else rng.choices(["edit", "view", "comment"], [0.75, 0.2, 0.05])[0]
                    events.append((f["file_id"], email, kind, t))
                t = session_end
                truth.append((email, f["file_id"], start, session_end))
                # 30 % de pauses courtes (le piège : elles ressemblent à du travail continu)
                t += timedelta(minutes=rng.uniform(2, 10) if rng.random() < 0.3 else rng.uniform(16, 45))
    return events, truth


def demo_files() -> list[dict]:
    """Les documents de setup_drive, avec des ids fictifs."""
    files = [{"file_id": f"demo-{i}", "name": name, "kind": kind, "client": client}
             for i, (client, name, kind) in enumerate(
                 [(c, n, k) for c, cfg in CLIENTS.items() for n, k in cfg["files"]] + [(INTERNAL_LABEL, n, k) for n, k in INTERNAL_FILES])]
    with connect() as conn:
        clients = dict(conn.execute("select name, id from clients").fetchall())
        with conn.cursor() as cur:
            cur.executemany(
                """insert into documents (file_id, name, mime_type, folder_path, client_id, attribution)
                   values (%s, %s, %s, %s, %s, 'dossier') on conflict (file_id) do nothing""",
                [(f["file_id"], f["name"], MIME[f["kind"]],
                  INTERNAL_LABEL if f["client"] == INTERNAL_LABEL else f"Clients/{f['client']}", clients.get(f["client"])) for f in files],
            )
    return files


def main():
    if FILES_MAP.exists():
        files = json.loads(FILES_MAP.read_text(encoding="utf-8"))["files"]
    else:
        from scripts.setup_drive import seed_reference_tables
        seed_reference_tables()
        files = demo_files()
        print(f"Pas de data/files.json : {len(files)} documents fictifs créés.")
    events, truth = simulate(files)
    with connect() as conn:
        conn.execute("delete from activity_events where source = 'synthetic'")
        conn.execute("delete from ground_truth_sessions where dataset = 'synthetic'")
        with conn.cursor() as cur:
            cur.executemany(
                """insert into activity_events (source, file_id, actor_email, event_type, occurred_at)
                   values ('synthetic', %s, %s, %s, %s) on conflict do nothing""",
                events,
            )
            cur.executemany(
                """insert into ground_truth_sessions (dataset, actor_email, file_id, started_at, ended_at)
                   values ('synthetic', %s, %s, %s, %s) on conflict do nothing""",
                truth,
            )
    print(f"{len(events)} événements et {len(truth)} sessions de vérité terrain simulés.")


if __name__ == "__main__":
    main()
