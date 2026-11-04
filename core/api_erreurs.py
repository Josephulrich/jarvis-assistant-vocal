"""Dire ce qui ne va pas comme le ferait une personne, et proposer une issue.

Jamais de trace, de code d'erreur ni de texte technique a voix haute.
"""
import re

import httpx


class ReponseDirecte(str):
    """Texte dit tel quel : le modele ne peut ni le reformuler ni annoncer une reussite."""


ACCES_GOOGLE_EXPIRE = ("Ton accès Google a expiré, je ne peux plus lire ton agenda. Pour le renouveler, "
                       "lance sur le PC la commande google_auth décrite dans docs/agenda.md.")


TECHNIQUE = re.compile(r"Traceback \(most recent|HTTPConnectionPool|HTTPSConnectionPool|Max retries exceeded|"
                       r"\b[45]\d\d (?:Client|Server) Error|\bConnectionError\b|\bReadTimeout\b|\bConnectTimeout\b|"
                       r"\bSSLError\b|\bJSONDecodeError\b|NewConnectionError|Errno \d+|status code [45]\d\d", re.I)


def _nom_outil(nom):
    return str(nom or "ce service").replace("_", " ")


def explication_statut(nom, code, anonyme=False):
    if code in (404, 410):
        return f"Visiblement, l'API {nom} n'est plus valable : son adresse n'existe plus"
    if code in (401, 402, 403):
        if anonyme:
            return f"{nom} refuse les connexions anonymes passant par Tor"
        return f"Visiblement, {nom} n'est plus ouverte à tous : elle demande désormais une clé ou un compte"
    if code == 429:
        return f"{nom} a reçu trop de demandes et me fait patienter"
    if code >= 500:
        return f"{nom} est en panne de son côté"
    return f"{nom} a refusé ma demande"


def explication_exception(nom, erreur, anonyme=False):
    if isinstance(erreur, httpx.TimeoutException):
        return f"{nom} met trop de temps à répondre" + (" à travers Tor" if anonyme else "")
    if isinstance(erreur, httpx.HTTPStatusError):
        return explication_statut(nom, erreur.response.status_code, anonyme)
    if isinstance(erreur, httpx.TransportError):
        return (f"Je n'arrive pas à joindre {nom} à travers Tor" if anonyme
                else f"Je n'arrive pas à joindre {nom} : le site ou ta connexion a un souci")
    if isinstance(erreur, (ValueError, KeyError, IndexError, TypeError)):
        return f"Visiblement, {nom} a changé sa façon de répondre et je ne la comprends plus"
    return f"{nom} ne fonctionne pas pour l'instant"


def humaniser(nom_outil, texte):
    """Remplace un resultat d'outil illisible par une phrase. Sinon, le rend intact."""
    if not isinstance(texte, str):
        return texte
    if "invalid_grant" in texte or "expired or revoked" in texte:
        return ReponseDirecte(ACCES_GOOGLE_EXPIRE)
    if not TECHNIQUE.search(texte):
        return texte
    return ReponseDirecte(f"Le service en ligne utilisé pour {_nom_outil(nom_outil)} ne répond pas "
                          "correctement. Vérifie ta connexion, ou réessaie dans un moment.")


def pour_exception(nom_outil, erreur):
    """Ce que dit Jarvis quand un outil a plante."""
    nom = _nom_outil(nom_outil)
    if "invalid_grant" in str(erreur):
        return ReponseDirecte(ACCES_GOOGLE_EXPIRE)
    if isinstance(erreur, (httpx.HTTPError, OSError)) or TECHNIQUE.search(f"{type(erreur).__name__} {erreur}"):
        return ReponseDirecte(f"Le service en ligne utilisé pour {nom} ne répond pas. Vérifie ta connexion, "
                              "ou réessaie dans un moment.")
    return ReponseDirecte(f"Je n'ai pas réussi à faire ça : l'outil {nom} a rencontré un problème. "
                          "Le détail est dans le journal, si tu veux qu'on regarde.")
