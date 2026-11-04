"""Renouvelle en une commande les acces Google de l'agenda et de Gmail.

    uv run python -m tools.google_auth

Le navigateur s'ouvre une fois par acces. Si le renouvellement revient chaque semaine,
l'application est restee en mode Test dans Google Cloud : voir docs/agenda.md.
"""
from core.config import reglage
from core.google_mail import service as service_gmail
from tools.agenda import _service as service_agenda


def main():
    print("Accès à l'agenda : valide la page qui s'ouvre dans ton navigateur.")
    agendas = service_agenda(reautoriser=True).calendarList().list().execute().get("items", [])
    print(f"Agenda relié : {len(agendas)} agenda(s) trouvé(s).")
    adresse = str(reglage("mail.adresse", "") or "").strip()
    if not adresse:
        raise SystemExit("Renseigne mail.adresse dans config.yaml pour relier Gmail.")
    print("Accès à Gmail : valide la seconde page.")
    service_gmail(adresse, reautoriser=True)
    print("Gmail relié. Relance Jarvis.")


if __name__ == "__main__":
    main()
