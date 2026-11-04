"""Connexion OAuth Gmail et client API local."""
from pathlib import Path

from core.config import reglage

SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/gmail.send",
]
_RACINE = Path(__file__).resolve().parent.parent
_SERVICES = {}


def _chemin(cle, defaut):
    chemin = Path(reglage(cle, defaut) or defaut)
    return chemin if chemin.is_absolute() else _RACINE / chemin


def service(adresse, reautoriser=False, sans_interaction=False):
    """Autorise le compte Gmail si nécessaire et renvoie le client API."""
    adresse = adresse.strip()
    if not reautoriser and adresse.casefold() in _SERVICES:
        return _SERVICES[adresse.casefold()]

    try:
        import truststore
        truststore.inject_into_ssl()   # antivirus qui inspecte les connexions HTTPS
    except Exception:
        pass
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    fichier_identifiants = _chemin(
        "mail.credentials",
        reglage("agenda.credentials", "google_credentials.json"),
    )
    fichier_jeton = _chemin("mail.token", "google_mail_token.json")

    credentials = None
    if fichier_jeton.exists() and not reautoriser:
        credentials = Credentials.from_authorized_user_file(
            str(fichier_jeton), SCOPES)

    if credentials and credentials.expired and credentials.refresh_token:
        try:
            credentials.refresh(Request())
        except RefreshError:           # jeton expire : on repasse par l'autorisation
            credentials = None

    if not credentials or not credentials.valid or not credentials.has_scopes(SCOPES):
        if sans_interaction:
            raise RuntimeError(
                "Gmail n'est pas encore autorisé. Lance d'abord "
                "'uv run python -m tools.mail_auth' pour ouvrir la page Google."
            )
        if not fichier_identifiants.exists():
            raise FileNotFoundError(
                f"Fichier d'identifiants OAuth Google absent : "
                f"{fichier_identifiants.name}. Le mot de passe indiqué dans "
                "config.yaml ne remplace pas ce fichier. Télécharge un client "
                "OAuth Google de type « Application de bureau », place le JSON "
                "à cet emplacement, active l'API Gmail dans le même projet "
                "Google Cloud, puis relance 'uv run python -m tools.mail_auth'. "
                "Étapes détaillées : docs/mail_triage.md."
            )
        flow = InstalledAppFlow.from_client_secrets_file(
            str(fichier_identifiants), SCOPES)
        credentials = flow.run_local_server(port=0)

    client = build("gmail", "v1", credentials=credentials, cache_discovery=False)
    profil = client.users().getProfile(userId="me").execute()
    adresse_google = profil.get("emailAddress", "")
    if adresse_google.casefold() != adresse.strip().casefold():
        raise RuntimeError(
            f"Le compte Google autorisé ({adresse_google}) ne correspond pas à "
            f"mail.adresse ({adresse}). Relance avec "
            "'uv run python -m tools.mail_auth --reauthorize'."
        )
    fichier_jeton.parent.mkdir(parents=True, exist_ok=True)
    fichier_jeton.write_text(credentials.to_json(), encoding="utf-8")
    _SERVICES[adresse.casefold()] = client
    return client
