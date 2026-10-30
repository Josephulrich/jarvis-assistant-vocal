"""Souvenirs des conversations passees (core/episodes.py) : chercher, tout oublier.

Lecture locale (N1, jamais exposee au MCP : ce sont des conversations privees).
Tout effacer est une suppression importante : N3, confirmation a chaque fois.
"""
from core import episodes
from core.registre import outil


@outil(
    nom="souvenirs",
    description="Retrouve des echanges passes avec l'utilisateur (questions et reponses "
                "datees). Pour 'tu te souviens quand on a parle de X', 'qu'est-ce que je "
                "t'avais dit sur Y', 'de quoi on a parle hier'.",
    parametres={"type": "object", "properties": {
        "recherche": {"type": "string", "description": "Sujet a retrouver."},
    }, "required": ["recherche"]},
)
def souvenirs(recherche: str) -> str:
    if not episodes.actif():
        return "La memoire des conversations est desactivee (memoire.episodes)."
    trouves = episodes.chercher(recherche, n=5)
    if not trouves:
        return "Je ne retrouve aucun echange sur ce sujet."
    return episodes.formater(trouves)


@outil(
    nom="oublier_conversations",
    description="Efface TOUTES les conversations memorisees (pas les preferences ni les "
                "projets). Seulement si l'utilisateur le demande explicitement.",
    confirmation=True,
    annonce=lambda a: "Je vais effacer definitivement toutes nos conversations memorisees.",
)
def oublier_conversations() -> str:
    nombre = episodes.effacer()
    return f"C'est fait : {nombre} echange(s) efface(s)." if nombre else "Il n'y avait rien a effacer."
