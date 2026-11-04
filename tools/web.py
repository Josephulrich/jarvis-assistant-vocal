import re
from core.util import sans_accents

_PREFIXES_RECHERCHE_DIRECTE = (
    "cherche sur le web ", "cherche sur internet ", "cherche sur le net ",
    "recherche sur le web ", "recherche sur internet ", "cherche en ligne ",
    "fais une recherche sur ", "fais une recherche web sur ",
)


def router_recherche_web(phrase: str, piece: str = ""):
    """Detecte une demande explicite de recherche web."""
    if piece:
        return None
    p = " ".join(re.sub(r"[^a-z0-9]+", " ", sans_accents(str(phrase or "").lower())).split())
    for prefixe in ("hey jarvis ", "jarvis ", "tu peux ", "peux tu ", "est ce que tu peux ", "s il te plait "):
        if p.startswith(prefixe):
            p = p[len(prefixe):].strip()

    for prefixe in _PREFIXES_RECHERCHE_DIRECTE:
        if p.startswith(prefixe):
            requete = p[len(prefixe):].strip()
            if requete:
                return "chercher_web", {"requete": requete}
    return None

"""Outil de recherche web (DuckDuckGo)."""
import logging

from core.registre import outil

LOG = logging.getLogger("jarvis.web")


@outil(
    nom="chercher_web",
    description="Cherche une information actuelle sur le web. A utiliser pour "
                "l'actualite, la meteo, les faits recents ou tout ce que tu ignores, jamais "
                "pour une reponse que tu connais deja. JAMAIS "
                "pour un fichier ou une ressource de l'utilisateur (CV, datasheet, rapport...) : "
                "chercher_fichier d'abord, le web seulement si rien n'est trouve sur le PC.",
    parametres={
        "type": "object",
        "properties": {"requete": {"type": "string", "description": "La recherche"}},
        "required": ["requete"],
    },
    lent=True,
    phrase_attente="Je cherche ça tout de suite.",
)
def chercher_web(requete: str = "", query: str = "", **_autres) -> str:
    """Cherche sur le web et renvoie les premiers resultats avec leurs sources."""
    requete = requete or query                 # un modele cloud ecrit parfois « query »
    LOG.info("web: requete %r", requete)
    try:
        from ddgs import DDGS
    except ImportError:
        try:
            from duckduckgo_search import DDGS
        except ImportError:
            return "La recherche web n'est pas installee."

    from core import anonymat
    from core.api_erreurs import ReponseDirecte
    # Toujours : un modele a deja envoye une adresse mail dictee a un moteur de recherche.
    requete, _ = anonymat.nettoyer(requete)
    if not requete:
        return ReponseDirecte("Je ne cherche pas de données personnelles sur le web.")
    proxy = None
    if anonymat.actif():               # curseur sur local : ni ton IP, ni tes donnees
        pret, raison = anonymat.assurer_tor()
        if not pret:
            return ReponseDirecte(f"Je n'ai rien envoyé, car je ne peux pas te garder anonyme : {raison}. "
                                  "Relance Docker, ou passe le curseur sur Gemma pour une connexion directe.")
        proxy = anonymat.adresse_proxy().replace("socks5://", "socks5h://")

    try:
        with (DDGS(proxy=proxy) if proxy else DDGS()) as ddgs:
            resultats = list(ddgs.text(requete, region="fr-fr", max_results=3))
        if not resultats:
            return "Aucun resultat."
        lignes = []
        for numero, resultat in enumerate(resultats, 1):
            titre = " ".join(str(resultat.get("title", "")).split())[:200]
            url = " ".join(str(resultat.get("href", "")).split())[:500]
            date = " ".join(str(resultat.get("date", "")).split())[:100]
            extrait = " ".join(str(resultat.get("body", "")).split())[:500]
            lignes.append(
                f"{numero}. {titre}\n"
                + (f"Date indiquée : {date}\n" if date else "")
                + (f"Source : {url}\n" if url else "")
                + extrait
            )
        return "\n\n".join(lignes)
    except Exception as e:
        return f"Recherche impossible : {e}"
