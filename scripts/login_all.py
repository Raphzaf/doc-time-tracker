"""Connecte les 4 comptes une fois pour toutes : python -m scripts.login_all"""
from doctime.config import ADMIN_EMAIL, TEAM
from doctime.google_auth import get_credentials

if __name__ == "__main__":
    for email in [ADMIN_EMAIL, *TEAM]:
        get_credentials(email)
    print("\nTous les comptes sont connectés.")
