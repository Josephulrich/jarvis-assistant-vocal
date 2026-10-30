"""Lance l'autorisation OAuth Gmail dans le navigateur."""
import argparse

from core.config import reglage
from core.google_mail import service


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--reauthorize", action="store_true",
        help="force une nouvelle autorisation Google dans le navigateur",
    )
    args = parser.parse_args()
    adresse = reglage("mail.adresse", "")
    if not isinstance(adresse, str) or not adresse.strip():
        raise SystemExit(
            "Renseigne d'abord mail.adresse dans config.yaml, puis relance cette commande."
        )
    try:
        service(adresse, reautoriser=args.reauthorize)
    except FileNotFoundError as erreur:
        raise SystemExit(str(erreur)) from None
    print(f"Compte Gmail autorisé : {adresse}")


if __name__ == "__main__":
    main()
