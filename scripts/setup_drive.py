"""Crée le drive partagé, les dossiers clients, les documents, et remplit les tables de référence.

Idempotent : on peut le relancer sans créer de doublons.
Usage : python -m scripts.setup_drive
"""
import json
import uuid

from googleapiclient.discovery import build

from doctime.config import ADMIN_EMAIL, CLIENTS, INTERNAL_FILES, INTERNAL_LABEL, MIME, ROOT, SHARED_DRIVE_NAME, TEAM
from doctime.db import connect
from doctime.google_auth import get_credentials

COMMON = {"supportsAllDrives": True}


def get_or_create_drive(drive) -> str:
    found = drive.drives().list(q=f"name = '{SHARED_DRIVE_NAME}'", useDomainAdminAccess=False).execute().get("drives", [])
    if found:
        return found[0]["id"]
    created = drive.drives().create(requestId=str(uuid.uuid4()), body={"name": SHARED_DRIVE_NAME}).execute()
    print(f"Drive partagé créé : {SHARED_DRIVE_NAME}")
    return created["id"]


def share_with_team(drive, drive_id: str) -> None:
    existing = drive.permissions().list(fileId=drive_id, fields="permissions(emailAddress)", **COMMON).execute()
    emails = {p.get("emailAddress", "").lower() for p in existing.get("permissions", [])}
    for email in TEAM:
        if email.lower() not in emails:
            drive.permissions().create(
                fileId=drive_id,
                body={"type": "user", "role": "writer", "emailAddress": email},
                sendNotificationEmail=False,
                **COMMON,
            ).execute()
            print(f"Accès donné à {email}")


def get_or_create(drive, drive_id: str, parent: str, name: str, mime: str) -> str:
    safe = name.replace("'", "\\'")
    q = f"name = '{safe}' and '{parent}' in parents and mimeType = '{mime}' and trashed = false"
    res = drive.files().list(q=q, corpora="drive", driveId=drive_id, includeItemsFromAllDrives=True, fields="files(id)", **COMMON).execute()
    if res.get("files"):
        return res["files"][0]["id"]
    created = drive.files().create(body={"name": name, "mimeType": mime, "parents": [parent]}, fields="id", **COMMON).execute()
    print(f"  créé : {name}")
    return created["id"]


def seed_reference_tables() -> None:
    with connect() as conn:
        for email, p in TEAM.items():
            conn.execute(
                """insert into people (email, full_name, role, loaded_hourly_cost) values (%s, %s, %s, %s)
                   on conflict (email) do update set full_name = excluded.full_name, role = excluded.role,
                   loaded_hourly_cost = excluded.loaded_hourly_cost""",
                (email, p["name"], p["role"], p["cost"]),
            )
        for name, c in CLIENTS.items():
            conn.execute(
                "insert into clients (name, monthly_fee) values (%s, %s) on conflict (name) do update set monthly_fee = excluded.monthly_fee",
                (name, c["fee"]),
            )
        conn.execute("insert into clients (name, monthly_fee) values (%s, null) on conflict (name) do nothing", (INTERNAL_LABEL,))
    print("Tables people et clients à jour.")


def main() -> None:
    drive = build("drive", "v3", credentials=get_credentials(ADMIN_EMAIL))
    drive_id = get_or_create_drive(drive)
    share_with_team(drive, drive_id)

    files = []
    clients_folder = get_or_create(drive, drive_id, drive_id, "Clients", MIME["folder"])
    for client, cfg in CLIENTS.items():
        folder = get_or_create(drive, drive_id, clients_folder, client, MIME["folder"])
        for name, kind in cfg["files"]:
            files.append({"file_id": get_or_create(drive, drive_id, folder, name, MIME[kind]), "name": name, "kind": kind, "client": client})
    internal = get_or_create(drive, drive_id, drive_id, INTERNAL_LABEL, MIME["folder"])
    for name, kind in INTERNAL_FILES:
        files.append({"file_id": get_or_create(drive, drive_id, internal, name, MIME[kind]), "name": name, "kind": kind, "client": INTERNAL_LABEL})

    (ROOT / "data").mkdir(exist_ok=True)
    (ROOT / "data" / "files.json").write_text(json.dumps({"drive_id": drive_id, "files": files}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{len(files)} documents prêts. Carte enregistrée dans data/files.json")
    seed_reference_tables()


if __name__ == "__main__":
    main()
