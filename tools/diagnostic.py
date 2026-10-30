"""Diagnostic des systemes : « Jarvis, etat des systemes ? » (voir core/diagnostic.py).

Lecture seule (N1) : modele, voix, reactivite mesuree, machine, disque, budget,
Hermes et erreurs recentes du journal. La synthese est dite telle quelle (final) ;
le detail ligne par ligne part dans le journal et la console.
Non expose au MCP : il revele l'etat interne de la machine.
"""
import logging
import re

from core import diagnostic
from core.registre import outil
from core.util import sans_accents

LOG = logging.getLogger("jarvis.diagnostic")

_DEMANDE = re.compile(
    r"\b(etat|statut|bilan|diagnostic|check[- ]?up|rapport) (des |de tes |du |de )?"
    r"(systemes?|jarvis|toi|fonctions|services)\b"
    r"|\b(fais|lance) (un |ton )?(diagnostic|check[- ]?up|autodiagnostic)\b"
    r"|\b(autodiagnostic|diagnostic complet)\b"
    r"|\btous (tes|les) systemes\b")


def router_diagnostic(phrase, piece=""):
    """Route deterministe : « etat des systemes », « fais un diagnostic »… sinon None."""
    p = " ".join(re.sub(r"[^a-z0-9 -]+", " ", sans_accents(str(phrase or "")).lower()).split())
    return ("etat_systemes", {}) if _DEMANDE.search(p) else None


@outil(
    nom="etat_systemes",
    description="Diagnostic complet de Jarvis : modele, voix, reactivite mesuree, "
                "machine, disque, budget, Hermes, erreurs recentes. Pour 'etat des "
                "systemes', 'fais un diagnostic', 'tout fonctionne ?', 'check-up'.",
    lent=True,
    phrase_attente="Je lance le diagnostic.",
    affichage="toujours",
    final=True,
)
def etat_systemes() -> str:
    resultats = diagnostic.bilan()
    LOG.info("diagnostic :\n%s", diagnostic.detail(resultats))
    print(diagnostic.detail(resultats))
    return diagnostic.phrase(resultats)
