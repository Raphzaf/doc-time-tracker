"""Configuration du projet.

Les secrets et ce qui change d'une installation à l'autre viennent du .env.
Le reste (équipe, clients, réglages de l'algo) est ici, parce que c'est une démo avec des données fictives :
dans une vraie version, ça viendrait de la base.
"""
import json
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

DOMAIN = os.getenv("WORKSPACE_DOMAIN", "demoblueberries.com")
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", f"raphael@{DOMAIN}")
DATABASE_URL = os.getenv("DATABASE_URL")
API_KEY = os.getenv("API_KEY")  # protège POST /sync sur l'API ; vide = sync désactivée par l'API
FILES_MAP = ROOT / "data" / "files.json"  # écrit par scripts.setup_drive


class ConfigError(RuntimeError):
    """Il manque un réglage pour faire tourner cette partie du projet."""


def database_url() -> str:
    if not DATABASE_URL or "[YOUR-PASSWORD]" in DATABASE_URL:
        raise ConfigError("DATABASE_URL manquant ou incomplet dans .env")
    return DATABASE_URL


def shared_drive_id() -> str:
    """L'id du drive partagé : SHARED_DRIVE_ID dans le .env, sinon la carte créée par setup_drive."""
    if os.getenv("SHARED_DRIVE_ID"):
        return os.environ["SHARED_DRIVE_ID"]
    if FILES_MAP.exists():
        return str(json.loads(FILES_MAP.read_text(encoding="utf-8"))["drive_id"])
    raise ConfigError("SHARED_DRIVE_ID absent du .env et data/files.json introuvable (lance scripts.setup_drive)")
SHARED_DRIVE_NAME = "Agence Démo"
TIMEZONE = "Europe/Paris"

# Équipe fictive : coût complet horaire (salaire + charges), en euros.
TEAM = {
    f"lea@{DOMAIN}": {"name": "Lea Levy", "role": "Consultante senior", "cost": 85},
    f"tom@{DOMAIN}": {"name": "Tom Harigton", "role": "Consultant", "cost": 60},
    f"sarah@{DOMAIN}": {"name": "Sarah Cohen", "role": "Cheffe de projet", "cost": 70},
}

# Clients fictifs : honoraires mensuels (EUR) et documents de travail.
CLIENTS = {
    "Bright Meridian": {"fee": 12000, "files": [("Proposition commerciale", "doc"), ("Budget 2027", "sheet"), ("Pitch board", "slides")]},
    "Dune Ceramics": {"fee": 6000, "files": [("Audit opérationnel", "doc"), ("Forecast", "sheet"), ("Board deck", "slides")]},
    "Nimbus Bedding": {"fee": 4000, "files": [("Contrat cadre", "doc"), ("Suivi mensuel", "sheet")]},
}
INTERNAL_LABEL = "Interne"

# Domaines e-mail des clients : un document partagé avec quelqu'un de ce domaine appartient à ce client.
CLIENT_DOMAINS = {
    "brightmeridian.com": "Bright Meridian",
    "duneceramics.com": "Dune Ceramics",
    "nimbusbedding.com": "Nimbus Bedding",
}
INTERNAL_FILES = [("Process qualité", "doc"), ("Planning équipe", "sheet")]

# Répartition du temps de chaque consultant (pour la simulation uniquement).
ASSIGNMENTS = {
    f"lea@{DOMAIN}": {"Bright Meridian": 0.50, "Dune Ceramics": 0.35, INTERNAL_LABEL: 0.15},
    f"tom@{DOMAIN}": {"Nimbus Bedding": 0.50, "Dune Ceramics": 0.30, "Bright Meridian": 0.10, INTERNAL_LABEL: 0.10},
    f"sarah@{DOMAIN}": {"Bright Meridian": 0.40, "Nimbus Bedding": 0.20, INTERNAL_LABEL: 0.40},
}

# Paramètres de l'algorithme de sessions.
SESSION_GAP_MIN = 15  # au-delà, on considère que la personne a arrêté
TAIL_MIN = 3          # temps crédité après la dernière action d'une session
ALGO_VERSION = "timeline-v2"
# Réglages par défaut du dashboard, calibrés sur les vraies données du 23-24/12 (erreur ~4 % contre 25 % avec 15/3).
# Début de la période affichée par défaut. Fixé pour la démo, afin que les chiffres restent ceux de la présentation
# quel que soit le jour du call ; None = les 21 derniers jours.
DEFAULT_PERIOD_START = "2026-12-06"
DEFAULT_GAP_MIN = 6
DEFAULT_TAIL_MIN = 1

MIME = {
    "doc": "application/vnd.google-apps.document",
    "sheet": "application/vnd.google-apps.spreadsheet",
    "slides": "application/vnd.google-apps.presentation",
    "folder": "application/vnd.google-apps.folder",
}

USER_SCOPES = [
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/documents",
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/presentations",
]
ADMIN_SCOPES = USER_SCOPES + [
    "https://www.googleapis.com/auth/drive.activity.readonly",
    "https://www.googleapis.com/auth/admin.reports.audit.readonly",
    "https://www.googleapis.com/auth/admin.directory.user.readonly",
]
