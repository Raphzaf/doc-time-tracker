"""Collecte : documents du drive partagé + événements (journal d'audit admin et Drive Activity).

Deux sources complémentaires :
- Journal d'audit Workspace (Admin SDK Reports) : modifications ET consultations, avec l'e-mail.
- API Drive Activity : modifications, créations, commentaires, plus rapide à remonter.

Les fonctions reçoivent les clients Google déjà construits (pas les identifiants) :
en test on leur passe des faux, sans réseau. Le parsing est séparé de l'appel pour la même raison.
"""
from collections.abc import Iterator
from datetime import datetime, timezone
from typing import Any, NamedTuple

from doctime.config import CLIENT_DOMAINS, CLIENTS, DOMAIN, INTERNAL_LABEL

# Les clients googleapiclient sont construits dynamiquement (discovery) : pas de types exploitables.
GoogleService = Any

# Le client Google retente lui-même les 429, les 5xx et les 403 « rate limit », avec un backoff
# exponentiel. Au-delà, l'erreur remonte et la source est marquée en échec (le curseur n'avance pas).
RETRIES = 5


class RawEvent(NamedTuple):
    source: str
    file_id: str
    actor_email: str
    event_type: str
    occurred_at: str
    raw: dict[str, Any]

AUDIT_MAP = {"view": "view", "preview": "view", "download": "view", "edit": "edit", "create": "create", "upload": "create"}
ACTIVITY_MAP = {"edit": "edit", "create": "create", "comment": "comment"}


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def attribute_client(path: list[str], name: str, share_domains: set[str]) -> tuple[str | None, str | None]:
    """Rattache un document à un client, du signal le plus fiable au moins fiable.

    1. dossier : Clients/<nom>/... (ou Interne/...)
    2. partage : le document est partagé avec une adresse du domaine du client
    3. titre   : le nom du client apparaît dans le titre du document
    """
    if len(path) >= 2 and path[0] == "Clients" and path[1] in CLIENTS:
        return path[1], "dossier"
    if path and path[0] == INTERNAL_LABEL:
        return INTERNAL_LABEL, "dossier"
    for domain in share_domains:
        if domain.lower() in CLIENT_DOMAINS:
            return CLIENT_DOMAINS[domain.lower()], "partage"
    lowered = name.lower()
    for client in CLIENTS:
        if client.lower() in lowered:
            return client, "titre"
    return None, None


def share_domains_of(drive: GoogleService, file_id: str) -> set[str]:
    perms = drive.permissions().list(fileId=file_id, supportsAllDrives=True,
                                     fields="permissions(emailAddress,domain)").execute(num_retries=RETRIES)
    out = set()
    for p in perms.get("permissions", []):
        email = p.get("emailAddress") or ""
        out.add((p.get("domain") or email.split("@")[-1]).lower())
    out.discard(DOMAIN.lower())
    out.discard("")
    return out


def list_documents(drive: GoogleService, drive_id: str) -> list[dict]:
    """Tous les fichiers du drive partagé, avec leur chemin et le client déduit du dossier."""
    items, token = {}, None
    while True:
        res = drive.files().list(
            corpora="drive", driveId=drive_id, includeItemsFromAllDrives=True, supportsAllDrives=True,
            q="trashed = false", pageSize=1000, pageToken=token,
            fields="nextPageToken, files(id, name, mimeType, parents, createdTime, webViewLink)",
        ).execute(num_retries=RETRIES)
        for f in res.get("files", []):
            items[f["id"]] = f
        token = res.get("nextPageToken")
        if not token:
            break

    def path_of(f: dict) -> list[str]:
        parts, parent = [], (f.get("parents") or [None])[0]
        while parent and parent in items:
            parts.append(items[parent]["name"])
            parent = (items[parent].get("parents") or [None])[0]
        return list(reversed(parts))

    docs = []
    for f in items.values():
        if f["mimeType"].endswith(".folder"):
            continue
        path = path_of(f)
        client, how = attribute_client(path, f["name"], set())
        if client is None:  # on ne lit les partages que pour les documents mal rangés (économie d'appels API)
            client, how = attribute_client(path, f["name"], share_domains_of(drive, f["id"]))
        docs.append({
            "file_id": f["id"], "name": f["name"], "mime_type": f["mimeType"], "folder_path": "/".join(path),
            "client": client, "attribution": how, "web_url": f.get("webViewLink"), "created_at": f.get("createdTime"),
        })
    return docs


def parse_audit_items(items: list[dict], known_files: set[str]) -> Iterator[RawEvent]:
    """Transforme des activités du journal d'audit en événements. Ignore les fichiers hors du drive suivi."""
    for act in items:
        email = act.get("actor", {}).get("email")
        at = act["id"]["time"]
        for ev in act.get("events", []):
            params = {p["name"]: p.get("value") for p in ev.get("parameters", [])}
            doc_id = params.get("doc_id")
            if not email or doc_id not in known_files:
                continue
            name = ev.get("name", "")
            kind = "comment" if "comment" in name else AUDIT_MAP.get(name, "other")
            yield RawEvent("admin_audit", doc_id, email.lower(), kind, at, {"event": name, "title": params.get("doc_title")})


def fetch_admin_audit(reports: GoogleService, since: datetime, known_files: set[str]) -> Iterator[RawEvent]:
    """Journal d'audit Drive (vues + modifications). Peut avoir quelques heures de retard côté Google."""
    req = reports.activities().list(userKey="all", applicationName="drive", startTime=_iso(since), maxResults=1000)
    while req is not None:
        resp = req.execute(num_retries=RETRIES)
        yield from parse_audit_items(resp.get("items", []), known_files)
        req = reports.activities().list_next(req, resp)


def people_directory(directory: GoogleService) -> dict[str, str]:
    """Associe les identifiants « people/123 » de Drive Activity aux e-mails, page par page."""
    out, token = {}, None
    while True:
        resp = directory.users().list(domain=DOMAIN, maxResults=200, pageToken=token).execute(num_retries=RETRIES)
        out.update({f"people/{u['id']}": u["primaryEmail"].lower() for u in resp.get("users", [])})
        token = resp.get("nextPageToken")
        if not token:
            return out


def parse_activities(activities: list[dict], people: dict[str, str], known_files: set[str]) -> Iterator[RawEvent]:
    """Transforme des activités Drive Activity en événements."""
    for a in activities:
        action = next(iter(a.get("primaryActionDetail", {"other": None})))
        kind = ACTIVITY_MAP.get(action, "other")
        at = a.get("timestamp") or a.get("timeRange", {}).get("endTime")
        emails = [people.get(x.get("user", {}).get("knownUser", {}).get("personName")) for x in a.get("actors", [])]
        for t in a.get("targets", []):
            file_id = t.get("driveItem", {}).get("name", "").split("/", 1)[-1]
            if file_id not in known_files:
                continue
            for email in filter(None, emails):
                yield RawEvent("drive_activity", file_id, email, kind, at, {"action": action})


def fetch_drive_activity(activity: GoogleService, people: dict[str, str], drive_id: str, since: datetime,
                         known_files: set[str]) -> Iterator[RawEvent]:
    body = {"ancestorName": f"items/{drive_id}", "filter": f'time >= "{_iso(since)}"', "pageSize": 100}
    while True:
        resp = activity.activity().query(body=body).execute(num_retries=RETRIES)
        yield from parse_activities(resp.get("activities", []), people, known_files)
        token = resp.get("nextPageToken")
        if not token:
            break
        body["pageToken"] = token
