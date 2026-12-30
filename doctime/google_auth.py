"""OAuth : un jeton par compte, stocké dans tokens/<email>.json."""
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from doctime.config import ADMIN_EMAIL, ADMIN_SCOPES, ROOT, USER_SCOPES

TOKENS_DIR = ROOT / "tokens"


def get_credentials(email: str) -> Credentials:
    scopes = ADMIN_SCOPES if email == ADMIN_EMAIL else USER_SCOPES
    TOKENS_DIR.mkdir(exist_ok=True)
    path = TOKENS_DIR / f"{email}.json"
    creds = None
    if path.exists():
        creds = Credentials.from_authorized_user_file(str(path), scopes)
        if creds.valid:
            return creds
        if creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
                path.write_text(creds.to_json(), encoding="utf-8")
                return creds
            except Exception:
                creds = None

    print(f"\n>>> Connexion Google requise pour {email}. Choisis CE compte dans le navigateur.")
    flow = InstalledAppFlow.from_client_secrets_file(str(ROOT / "credentials.json"), scopes)
    creds = flow.run_local_server(port=0, login_hint=email, prompt="select_account consent")

    actual = build("drive", "v3", credentials=creds).about().get(fields="user(emailAddress)").execute()["user"]["emailAddress"]
    if actual.lower() != email.lower():
        raise SystemExit(f"Mauvais compte : connecté en {actual}, attendu {email}. Relance la commande.")
    path.write_text(creds.to_json(), encoding="utf-8")
    print(f"    OK, jeton enregistré pour {email}")
    return creds
