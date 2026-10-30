"""Modules optionnels : capacites personnelles hors du coeur de Jarvis.

Le coeur reste centre sur l'assistant ingenieur (voix, CAO, code, vision, maison,
agenda...). Les integrations liees a un usage personnel sont regroupees en modules
desactives par defaut ; on les active dans config.yaml :

    modules:
      actifs: [contenu, admin]

Un module inactif : ses outils ne sont ni proposes au LLM, ni exposes au MCP, ni
executables, et ses taches de fond ne demarrent pas. Ses fichiers restent dans
tools/ (rien n'est supprime).
"""
from core.config import reglage

# groupe -> fichiers de tools/ concernes
OPTIONNELS = {
    "contenu": frozenset({"instagram", "loopstr", "contenu", "suivi", "obs", "discord_bot"}),
    "admin": frozenset({"factures", "finances", "colis"}),
}

_GROUPE_DU_MODULE = {m: g for g, mods in OPTIONNELS.items() for m in mods}


def groupes_actifs():
    """Groupes optionnels actives dans la configuration."""
    valeur = reglage("modules.actifs", []) or []
    if isinstance(valeur, str):
        valeur = [valeur]
    return {str(v).strip().lower() for v in valeur if str(v).strip()}


def groupe(module):
    """Groupe optionnel d'un fichier de tools/ (ex. "obs" -> "contenu"), ou None."""
    return _GROUPE_DU_MODULE.get(module)


def actif(module):
    """Vrai si ce fichier de tools/ est utilisable : coeur, ou groupe active."""
    g = groupe(module)
    return g is None or g in groupes_actifs()
