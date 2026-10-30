"""Garde-fou d'honnetete : Jarvis n'annonce jamais une action qu'aucun outil n'a executee.

Un petit modele local peut repondre « c'est fait » ou « je lance la musique » sans avoir
appele le moindre outil. Avant de prononcer la reponse finale d'un tour, la boucle de
dialogue (jarvis.py, core/satellite.py) passe le texte ici avec le nombre d'outils
reellement executes : une affirmation d'action sans outil est remplacee par un aveu
clair. Une reponse vide n'est jamais transformee en « c'est fait ».
"""
import logging
import re

from core.util import sans_accents

LOG = logging.getLogger("jarvis.honnetete")

AUCUNE_ACTION = ("Je n'ai rien fait : je n'ai trouvé aucun outil pour exécuter cette demande. "
                 "Reformule-la, par exemple « joue … » pour de la musique.")
SANS_REPONSE = "Je n'ai pas réussi à traiter cette demande."

_VERBES_PRESENT = (
    "lance", "relance", "joue", "mets", "demarre", "ouvre", "ferme", "coupe", "eteins",
    "allume", "envoie", "appelle", "reserve", "ajoute", "cree", "supprime", "note",
    "regle", "monte", "baisse", "programme", "active", "desactive", "enregistre", "exporte",
)
_PARTICIPES = (
    "lance", "relance", "joue", "mis", "demarre", "ouvert", "ferme", "coupe", "eteint",
    "allume", "envoye", "appele", "reserve", "ajoute", "cree", "supprime", "note",
    "regle", "monte", "baisse", "programme", "active", "desactive", "enregistre", "exporte",
)
_PARTICIPES_CONFIRMATION = (
    "ajoute", "cree", "supprime", "envoye", "reserve", "note", "enregistre", "exporte",
)
_AFFIRMATION = re.compile(
    r"\bc est (fait|parti|lance|ouvert|en cours|regle|note|bon c est fait)\b"
    r"|\bje (" + "|".join(_VERBES_PRESENT) + r")\b"
    r"|\bj ai (bien )?(" + "|".join(_PARTICIPES) + r")\b"
    r"|\best (?:bien )?(" + "|".join(_PARTICIPES_CONFIRMATION) + r")\b"
    r"|\ba bien ete (" + "|".join(_PARTICIPES_CONFIRMATION) + r")\b"
    r"|\b(musique|lecture|video|chanson) (est )?(lancee|en cours)\b"
    r"|\bvoila (c est|la musique|je)\b"
)


def _normaliser(texte):
    t = sans_accents(str(texte or "").lower())
    return re.sub(r"[^a-z0-9]+", " ", t)


def affirme_une_action(texte):
    """Vrai si la reponse pretend avoir agi (« c'est fait », « je lance… », « j'ai ouvert… »)."""
    return bool(_AFFIRMATION.search(_normaliser(texte)))


def verifier(texte, outils_executes):
    """Reponse finale autorisee a etre prononcee.

    outils_executes : nombre d'outils reellement executes pendant ce tour."""
    texte = str(texte or "").strip()
    if not texte:
        return SANS_REPONSE
    if outils_executes == 0 and affirme_une_action(texte):
        LOG.warning("affirmation d'action sans aucun outil execute, remplacee : %r", texte[:160])
        return AUCUNE_ACTION
    return texte
