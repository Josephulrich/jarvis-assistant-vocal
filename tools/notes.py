"""Notes de Jarvis : tes idees de contenu, courses, taches...

Stockees localement dans la base de core/taches.py (donnees/taches.sqlite, jamais
versionnee) : « courses » et « taches » deviennent des taches a cocher, le reste (idees,
notes...) des notes. Une note garde sa date et sa source (voix, iPhone...).

Alimente par la voix ("note que...", "note cette idee...") et par le pont iPhone
(core.pont_iphone). Outils vocaux : noter, sortir_idee (pioche au hasard), notes_du_jour.
Lister, cocher, retirer : tools/taches.py.
"""
import datetime as dt
import logging
import random
from pathlib import Path

from core.registre import outil
from core.util import sans_accents

LOG = logging.getLogger("jarvis")

CATEGORIES = {
    "idees": ["idee", "contenu", "video", "reel", "post", "script", "sujet", "concept"],
    "courses": ["acheter", "course", "liste", "magasin", "supermarche", "panier"],
    "taches": ["faire", "tache", "todo", "rappel", "penser a", "ne pas oublier"],
}
DEFAUT = "idees"


def _fichier(categorie):
    """Nom normalise de la categorie (sous forme de chemin, pour .stem)."""
    cat = sans_accents(categorie or DEFAUT).lower().strip() or DEFAUT
    cat = "".join(c for c in cat if c.isalnum() or c == "_") or DEFAUT
    return Path(f"{cat}.md")


def categoriser(contenu):
    """Choisit une categorie pour une note (categories connues + heuristique)."""
    plat = sans_accents((contenu or "").lower())
    for cat, mots in CATEGORIES.items():
        if any(m in plat for m in mots):
            return cat
    return DEFAUT


def ajouter_note(contenu, categorie=None, source="voix"):
    """Ajoute une note (ou une tache pour « courses » / « taches ») a la base locale.
    Renvoie (categorie, ligne lisible)."""
    from core import taches
    contenu = (contenu or "").strip()
    if not contenu:
        return None, ""
    cat = _fichier((categorie or "").strip() or categoriser(contenu)).stem
    genre = "tache" if cat in ("courses", "taches") else "note"
    element = taches.ajouter(contenu, genre, cat, source)
    horo = dt.datetime.fromtimestamp(element.cree).strftime("%Y-%m-%d %H:%M")
    LOG.info("note ajoutee (%s, via %s) : %s", cat, source, contenu[:80])
    return cat, f"- [{horo}] {contenu} _(via {source})_\n"


def _elements(categorie):
    from core import taches
    return taches.elements(liste=categorie, faits=None)


# ------------------------------------------------------------------- outils

@outil(
    nom="sortir_idee",
    description="Pioche AU HASARD une idee de contenu dans tes notes et te la lit. "
                "Pour 'sors-moi une idee', 'donne-moi une idee de contenu', 'sur quoi "
                "je pourrais bosser'.",
    mcp_expose=False,
)
def sortir_idee() -> str:
    idees = _elements("idees")
    if not idees:
        return ("Tu n'as pas encore d'idees notees. Envoie-m'en depuis ton iPhone ou "
                "dis 'note cette idee : ...'.")
    return f"Voila une idee a creuser : {random.choice(idees).texte}"


@outil(
    nom="notes_du_jour",
    description="Resume les notes que tu as prises aujourd'hui (toutes categories). "
                "Pour 'qu'est-ce que j'ai note aujourd'hui', 'mes notes du jour'.",
    mcp_expose=False,
)
def notes_du_jour() -> str:
    from core import taches
    minuit = dt.datetime.combine(dt.date.today(), dt.time()).timestamp()
    trouve = [f"{e.liste} : {e.texte}" for e in taches.elements(faits=None, depuis=minuit)]
    if not trouve:
        return "Tu n'as rien note aujourd'hui."
    apercu = " ; ".join(trouve[:8])
    return f"Aujourd'hui tu as note {len(trouve)} chose(s) : {apercu}."


@outil(
    nom="noter",
    description="Enregistre une note/idee que l'utilisateur dicte. Pour 'note que ...', 'note "
                "cette idee : ...', 'ajoute a mes courses : ...'. Choisis la categorie (notes, "
                "idees, courses, taches) selon le contenu.",
    parametres={
        "type": "object",
        "properties": {
            "contenu": {"type": "string", "description": "Le texte de la note."},
            "categorie": {"type": "string",
                          "description": "notes, idees, courses, taches... (optionnel, devine sinon)."},
        },
        "required": ["contenu"],
    },
    mcp_expose=False,
    final=True,
)
def noter(contenu: str, categorie: str = "") -> str:
    cat, _ = ajouter_note(contenu, categorie, source="voix")
    if not cat:
        return "Je n'ai rien a noter."
    return f"C'est note dans {'tes notes' if cat == 'notes' else cat} : {contenu.strip()}."
