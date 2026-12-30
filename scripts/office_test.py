"""Prépare le test des fichiers Office et du rattachement par titre.

- dépose un vrai .pptx et un vrai .xlsx (non convertis) dans Clients/Bright Meridian, au nom de Lea ;
- crée à la racine du drive un Google Doc mal rangé, « Bright Meridian - notes de réunion », au nom de Tom.

Ensuite : modifier ces fichiers à la main dans le navigateur (voir README), attendre, puis lancer le pipeline.
Usage : python -m scripts.office_test
"""
import json

from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from doctime.config import DOMAIN, MIME, ROOT
from doctime.google_auth import get_credentials

OFFICE = {
    "Revue trimestrielle Bright Meridian.pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "Budget détaillé Bright Meridian.xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
COMMON = {"supportsAllDrives": True}


def find(drive, drive_id, q):
    res = drive.files().list(q=q + " and trashed = false", corpora="drive", driveId=drive_id,
                             includeItemsFromAllDrives=True, fields="files(id, name, webViewLink)", **COMMON).execute()
    return res.get("files", [])


def main():
    drive_id = json.loads((ROOT / "data" / "files.json").read_text(encoding="utf-8"))["drive_id"]
    lea = build("drive", "v3", credentials=get_credentials(f"lea@{DOMAIN}"))
    tom_creds = get_credentials(f"tom@{DOMAIN}")
    tom = build("drive", "v3", credentials=tom_creds)

    clients = find(lea, drive_id, f"name = 'Clients' and '{drive_id}' in parents and mimeType = '{MIME['folder']}'")[0]["id"]
    bright = find(lea, drive_id, f"name = 'Bright Meridian' and '{clients}' in parents and mimeType = '{MIME['folder']}'")[0]["id"]

    links = []
    for name, mime in OFFICE.items():
        existing = find(lea, drive_id, f"name = '{name}' and '{bright}' in parents")
        if existing:
            f = existing[0]
        else:
            media = MediaFileUpload(str(ROOT / "data" / "office" / name), mimetype=mime)
            f = lea.files().create(body={"name": name, "parents": [bright]}, media_body=media,
                                   fields="id, name, webViewLink", **COMMON).execute()
            print(f"Déposé (format Office conservé) : {name}")
        links.append((f["name"], f["webViewLink"]))

    title = "Bright Meridian - notes de réunion"
    existing = find(tom, drive_id, f"name = '{title}' and '{drive_id}' in parents")
    if existing:
        doc = existing[0]
    else:
        doc = tom.files().create(body={"name": title, "mimeType": MIME["doc"], "parents": [drive_id]},
                                 fields="id, name, webViewLink", **COMMON).execute()
        print(f"Créé à la racine (mal rangé exprès) : {title}")
    docs = build("docs", "v1", credentials=tom_creds)
    for line in ["Participants : CFO Bright Meridian, Tom.", "Décision : revoir le périmètre du reporting mensuel.", "Action : envoyer le chiffrage avant vendredi."]:
        docs.documents().batchUpdate(documentId=doc["id"], body={"requests": [{"insertText": {"endOfSegmentLocation": {}, "text": line + "\n"}}]}).execute()
    links.append((doc["name"], doc["webViewLink"]))

    print("\nOuvre ces liens dans une fenêtre privée connectée en lea@ (Office) ou tom@ (notes) :")
    for name, url in links:
        print(f"- {name} : {url}")


if __name__ == "__main__":
    main()
