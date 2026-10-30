"""Lecture du fichier .env a la racine du projet (secrets locaux, jamais versionne).

    valeur("FLUX1_API_KEY") -> la valeur, ou "" si absente

Une variable d'environnement deja definie l'emporte sur le fichier. Format accepte :
NOM=valeur, NOM="valeur", export NOM=valeur, lignes vides et commentaires (#).
Aucune valeur n'est jamais journalisee ni affichee par ce module.
"""
import os
import re
from pathlib import Path

FICHIER = Path(__file__).resolve().parent.parent / ".env"


def lire(fichier=None):
    """Toutes les variables du .env (dict). {} si le fichier est absent ou illisible."""
    chemin = Path(fichier or FICHIER)
    try:
        texte = chemin.read_text(encoding="utf-8-sig")
    except OSError:
        return {}
    valeurs = {}
    for ligne in texte.splitlines():
        m = re.match(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$", ligne)
        if not m or ligne.lstrip().startswith("#"):
            continue
        brut = m.group(2).strip()
        if len(brut) >= 2 and brut[0] == brut[-1] and brut[0] in "\"'":
            brut = brut[1:-1]
        else:
            brut = re.sub(r"\s+#.*$", "", brut)          # commentaire en fin de ligne
        valeurs[m.group(1)] = brut
    return valeurs


def valeur(nom, fichier=None):
    return os.environ.get(nom) or lire(fichier).get(nom, "")
