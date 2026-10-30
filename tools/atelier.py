"""Atelier : simulation, calcul long, traitement de donnees, graphiques (core/atelier.py).

Le code tourne dans un conteneur Docker sans reseau ni acces aux fichiers de la
machine : l'executer ne peut rien abimer, d'ou le niveau N1 (sans confirmation).
Pour agir SUR le PC (fichiers, applications), c'est executer_script_python, en N2.
Non expose au MCP : il consomme du processeur.
"""
import logging
import os

from core import atelier
from core.config import reglage
from core.registre import outil

LOG = logging.getLogger("jarvis.atelier")


def _ouvrir(fichier):
    """Montre un graphique produit (visionneuse Windows), si le reglage le permet."""
    if not bool(reglage("atelier.ouvrir_graphiques", True)):
        return False
    try:
        os.startfile(str(fichier))            # noqa: S606 (fichier produit par l'atelier)
        return True
    except (AttributeError, OSError):
        return False


@outil(
    nom="atelier_python",
    description="Execute un script Python dans l'atelier ISOLE (sans reseau, sans acces aux "
                "fichiers du PC) avec numpy, scipy, sympy, pandas, matplotlib et pint. Pour "
                "une simulation, un calcul long ou iteratif, une resolution d'equations, un "
                "traitement de donnees ou un graphique. Le script imprime ses resultats "
                "(print) et enregistre ses graphiques dans le dossier courant (ex. "
                "plt.savefig('courbe.png')). En cas d'erreur, lis la trace, corrige et "
                "relance. Pour un simple calcul chiffre, prefere l'outil calculer.",
    parametres={
        "type": "object",
        "properties": {
            "code": {"type": "string", "description": "Script Python complet et autonome."},
            "description": {"type": "string", "description": "Ce que fait le script, en quelques mots."},
        },
        "required": ["code", "description"],
    },
    lent=True,
    phrase_attente="Je lance ça dans l'atelier.",
)
def atelier_python(code: str, description: str = "") -> str:
    r = atelier.executer(code)
    atelier.nettoyer()
    if not r.ok and not r.dossier:
        return f"Atelier indisponible : {r.erreur}"
    morceaux = []
    if r.sortie:
        morceaux.append(f"Sortie :\n{r.sortie}")
    if r.fichiers:
        graphiques = [f for f in r.fichiers if f.suffix.lower() in (".png", ".jpg", ".svg")]
        montre = graphiques and _ouvrir(graphiques[0])
        morceaux.append("Fichiers produits : " + ", ".join(f.name for f in r.fichiers)
                        + (f" ({graphiques[0].name} est affiche)" if montre else ""))
    if r.ok:
        return "Execution reussie. " + ("\n".join(morceaux) or "Aucune sortie (ajoute des print).")
    return ("Le script a echoue. Erreur :\n" + r.erreur
            + ("\n" + "\n".join(morceaux) if morceaux else "")
            + "\nCorrige le script et relance-le.")
