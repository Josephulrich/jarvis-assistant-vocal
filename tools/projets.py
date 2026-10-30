"""Projets de l'utilisateur : noter une decision ou une etape, savoir ou on en est.

Regroupes sous la facade « projets » (core/facades.py). Donnees locales
(core/projets.py). Supprimer un projet est une suppression importante : N3,
confirmation a chaque fois.
"""
from core import projets
from core.registre import outil

_NOM = {"type": "string", "description": "Nom du projet (ex. 'drone', 'site web')."}


@outil(
    nom="projet_noter",
    description="Enregistre l'avancement d'un projet de l'utilisateur : une decision prise, "
                "une etape a faire, une description ou un statut (idee, en cours, en pause, "
                "termine). Cree le projet s'il n'existe pas. A appeler quand il dit 'pour le "
                "drone on part sur...', 'note pour le projet X : ...', 'il faut encore ...'.",
    parametres={"type": "object", "properties": {
        "nom": _NOM,
        "decision": {"type": "string", "description": "Decision prise (optionnel)."},
        "etape": {"type": "string",
                  "description": "Chose qui reste a faire (« il faut encore… », « reste a… »)."},
        "description": {"type": "string", "description": "Ce qu'est le projet (optionnel)."},
        "statut": {"type": "string", "enum": list(projets.STATUTS)},
    }, "required": ["nom"]},
)
def projet_noter(nom: str, decision: str = "", etape: str = "", description: str = "",
                 statut: str = "") -> str:
    return projets.noter(nom, decision, etape, description, statut)


@outil(
    nom="projet_etat",
    description="Dit ou en est un projet : statut, decisions datees, etapes restantes. Pour "
                "'ou en est le drone', 'qu'est-ce qu'on avait decide pour X', 'il reste quoi'.",
    parametres={"type": "object", "properties": {"nom": _NOM}, "required": ["nom"]},
)
def projet_etat(nom: str) -> str:
    return projets.etat(nom)


@outil(
    nom="projet_lister",
    description="Liste les projets connus et leur statut. Pour 'mes projets', 'sur quoi je bosse'.",
)
def projet_lister() -> str:
    return projets.lister()


@outil(
    nom="projet_etape_faite",
    description="Coche une etape terminee d'un projet. Pour 'le chassis est commande', "
                "'c'est fait pour X'.",
    parametres={"type": "object", "properties": {
        "nom": _NOM,
        "etape": {"type": "string", "description": "Etape terminee (quelques mots suffisent)."},
    }, "required": ["nom", "etape"]},
)
def projet_etape_faite(nom: str, etape: str) -> str:
    return projets.terminer_etape(nom, etape)


@outil(
    nom="projet_supprimer",
    description="Supprime definitivement un projet et tout son historique. Seulement si "
                "l'utilisateur le demande explicitement.",
    parametres={"type": "object", "properties": {"nom": _NOM}, "required": ["nom"]},
    confirmation=True,
    annonce=lambda a: f"Je vais supprimer definitivement le projet {a.get('nom', '')} et son historique.",
)
def projet_supprimer(nom: str) -> str:
    return projets.supprimer(nom)
