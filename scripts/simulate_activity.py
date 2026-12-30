"""Fait travailler l'équipe fictive sur les documents, en temps réel, via les API Google.

Chaque consultant ouvre des sessions de travail (10 à 40 min) sur des documents choisis selon
sa répartition, avec une modification toutes les 1 à 4 minutes, puis une pause.
Les modifications sont faites avec le compte de chaque personne : Google les journalise à son nom.

Chaque session réellement effectuée est aussi enregistrée dans ground_truth_sessions :
c'est la « vérité terrain » qui permet de mesurer la précision de l'algorithme.

Astuce : lance-la pendant les heures de bureau de Paris (17h-1h au Japon).
Usage : python -m scripts.simulate_activity --minutes 120
"""
import argparse
import json
import random
import threading
import time
import uuid
from datetime import datetime, timedelta

from googleapiclient.discovery import build

from doctime.config import ASSIGNMENTS, ROOT, TEAM
from doctime.db import connect
from doctime.google_auth import get_credentials

LINES = [
    "Point d'avancement : hypothèses validées avec le client.",
    "Mise à jour des chiffres après l'appel de ce matin.",
    "Ajout des risques identifiés et du plan d'action.",
    "Révision de la marge par ligne de service.",
    "Synthèse pour le comité de direction.",
    "Correction des écarts entre budget et réel.",
    "Nouvelle version du planning de livraison.",
    "Retours intégrés après relecture.",
]


def edit(services, f, who):
    text = f"[{datetime.now():%d/%m %H:%M}] {random.choice(LINES)} ({who})"
    if f["kind"] == "doc":
        services["docs"].documents().batchUpdate(
            documentId=f["file_id"], body={"requests": [{"insertText": {"endOfSegmentLocation": {}, "text": text + "\n"}}]}
        ).execute()
    elif f["kind"] == "sheet":
        services["sheets"].spreadsheets().values().append(
            spreadsheetId=f["file_id"], range="A1", valueInputOption="USER_ENTERED", insertDataOption="INSERT_ROWS",
            body={"values": [[datetime.now().strftime("%Y-%m-%d %H:%M"), who, random.choice(LINES), random.randint(500, 15000)]]},
        ).execute()
    else:
        slides = services["slides"].presentations().get(presentationId=f["file_id"], fields="slides(objectId)").execute().get("slides", [])
        requests = []
        if not slides or random.random() < 0.2:
            slide_id = "s" + uuid.uuid4().hex[:12]
            requests.append({"createSlide": {"objectId": slide_id, "slideLayoutReference": {"predefinedLayout": "BLANK"}}})
        else:
            slide_id = slides[-1]["objectId"]
        box = "t" + uuid.uuid4().hex[:12]
        requests += [
            {"createShape": {"objectId": box, "shapeType": "TEXT_BOX", "elementProperties": {
                "pageObjectId": slide_id,
                "size": {"width": {"magnitude": 420, "unit": "PT"}, "height": {"magnitude": 40, "unit": "PT"}},
                "transform": {"scaleX": 1, "scaleY": 1, "translateX": random.randint(20, 260), "translateY": random.randint(20, 300), "unit": "PT"}}}},
            {"insertText": {"objectId": box, "text": text}},
        ]
        services["slides"].presentations().batchUpdate(presentationId=f["file_id"], body={"requests": requests}).execute()


def now():
    return datetime.now().astimezone()


def record_truth(email, file_id, start, end, log_lock):
    try:
        with connect() as conn:
            conn.execute(
                """insert into ground_truth_sessions (dataset, actor_email, file_id, started_at, ended_at)
                   values ('real', %s, %s, %s, %s) on conflict do nothing""",
                (email, file_id, start, end),
            )
    except Exception as exc:
        with log_lock:
            print(f"  ! vérité terrain non enregistrée : {exc}")


def worker(email, files, end_at, log_lock):
    creds = get_credentials(email)
    services = {
        "docs": build("docs", "v1", credentials=creds),
        "sheets": build("sheets", "v4", credentials=creds),
        "slides": build("slides", "v1", credentials=creds),
    }
    who = TEAM[email]["name"].split()[0]
    weights = ASSIGNMENTS[email]
    clients = list(weights)
    time.sleep(random.uniform(0, 60))
    while now() < end_at:
        client = random.choices(clients, weights=[weights[c] for c in clients])[0]
        f = random.choice([x for x in files if x["client"] == client])
        session_start = now()
        session_end = min(end_at, session_start + timedelta(minutes=random.randint(10, 40)))
        with log_lock:
            print(f"{session_start:%H:%M} {who} commence « {f['name']} » ({client}) jusqu'à {session_end:%H:%M}")
        while now() < session_end:
            try:
                edit(services, f, who)
            except Exception as exc:  # on continue : une erreur ponctuelle ne doit pas tout arrêter
                with log_lock:
                    print(f"  ! {who} : {exc}")
            time.sleep(min(random.uniform(60, 240), max(1, (session_end - now()).total_seconds())))
        record_truth(email, f["file_id"], session_start, now(), log_lock)
        pause = random.uniform(120, 600)
        with log_lock:
            print(f"{now():%H:%M} {who} fait une pause de {pause/60:.0f} min")
        time.sleep(pause)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--minutes", type=int, default=120)
    args = parser.parse_args()
    files = json.loads((ROOT / "data" / "files.json").read_text(encoding="utf-8"))["files"]
    for email in TEAM:  # connexions d'abord, une par une
        get_credentials(email)
    end_at = now() + timedelta(minutes=args.minutes)
    lock = threading.Lock()
    threads = [threading.Thread(target=worker, args=(e, files, end_at, lock), daemon=True) for e in TEAM]
    for t in threads:
        t.start()
    print(f"Simulation lancée jusqu'à {end_at:%H:%M}. Ctrl+C pour arrêter.")
    try:
        for t in threads:
            t.join()
    except KeyboardInterrupt:
        print("Arrêt demandé.")


if __name__ == "__main__":
    main()
