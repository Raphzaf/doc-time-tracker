"""Importe la vérité terrain d'une simulation déjà jouée, à partir de son journal console.

Utile pour la simulation du 23/12, lancée avant l'enregistrement automatique.
Usage : python -m scripts.import_truth_log data/sim_log_2026-12-23.txt 2026-12-23
Le journal est en heure locale du PC.
"""
import json
import re
import sys
from datetime import datetime

from doctime.config import ROOT, TEAM
from doctime.db import connect

START = re.compile(r"^(\d{2}):(\d{2}) (\w+) commence « (.+) » \((.+)\) jusqu'à (\d{2}):(\d{2})")


def parse(text: str, day: str, files: list[dict]):
    by_first_name = {v["name"].split()[0]: k for k, v in TEAM.items()}
    file_ids = {(f["name"], f["client"]): f["file_id"] for f in files}
    tz = datetime.now().astimezone().tzinfo
    rows = []
    for line in text.splitlines():
        m = START.match(line.strip())
        if not m:
            continue
        h1, m1, who, doc, client, h2, m2 = m.groups()
        start = datetime.fromisoformat(f"{day}T{h1}:{m1}").replace(tzinfo=tz)
        end = datetime.fromisoformat(f"{day}T{h2}:{m2}").replace(tzinfo=tz)
        rows.append((by_first_name[who], file_ids[(doc, client)], start, end))
    return rows


if __name__ == "__main__":
    path, day = sys.argv[1], sys.argv[2]
    files = json.loads((ROOT / "data" / "files.json").read_text(encoding="utf-8"))["files"]
    rows = parse((ROOT / path).read_text(encoding="utf-8"), day, files)
    with connect() as conn, conn.cursor() as cur:
        cur.executemany(
            """insert into ground_truth_sessions (dataset, actor_email, file_id, started_at, ended_at)
               values ('real', %s, %s, %s, %s) on conflict do nothing""",
            rows,
        )
    print(f"{len(rows)} sessions de vérité terrain importées.")
