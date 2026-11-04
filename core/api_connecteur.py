"""Interroge un service du catalogue et rend un texte court, ou une explication humaine."""
import datetime as dt
import json
import logging
import re
import xml.etree.ElementTree as ET
from urllib.parse import quote

import httpx

from core import anonymat
from core.api_catalogue import SERVICES
from core.api_erreurs import ReponseDirecte, explication_exception, explication_statut

LOG = logging.getLogger("jarvis.api")
SORTIE_MAX = 1800
VALEUR_MAX = 320
ATOM = "{http://www.w3.org/2005/Atom}"


def _chemin(objet, chemin):
    """« a.0.b » dans un objet JSON ; None si le chemin n'existe pas."""
    for morceau in filter(None, str(chemin).split(".")):
        if isinstance(objet, dict):
            objet = objet.get(morceau)
        elif isinstance(objet, list) and morceau.lstrip("-").isdigit() and -len(objet) <= int(morceau) < len(objet):
            objet = objet[int(morceau)]
        else:
            return None
    return objet


def _propre(valeur, maximum=VALEUR_MAX):
    if isinstance(valeur, int) and valeur > 10**11:      # horodatage en millisecondes
        return dt.datetime.fromtimestamp(valeur / 1000, dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    texte = json.dumps(valeur, ensure_ascii=False) if isinstance(valeur, (dict, list)) else str(valeur)
    texte = " ".join(re.sub(r"<[^>]+>", " ", texte).split())
    return texte[:maximum] + ("…" if len(texte) > maximum else "")


def _etiquette(champ):
    """« artist-credit.0.name » -> « artist-credit name » : « name » seul ne dirait rien."""
    noms = [m for m in champ.split(".") if not m.isdigit()]
    return " ".join(noms[-2:]) if noms[-1] in ("name", "en", "value", "title", "romaji", "rating", "all") else noms[-1]


def _une_ligne(element, champs, maximum=VALEUR_MAX):
    if not isinstance(element, dict) or not champs:
        return _propre(element, maximum)
    morceaux = []
    for champ in champs:
        valeur = _chemin(element, champ)
        if valeur not in (None, "", [], {}):
            morceaux.append(f"{_etiquette(champ)} : {_propre(valeur, maximum)}")
    return " ; ".join(morceaux)


def mettre_en_forme(service, donnees):
    """Le contenu utile de la reponse, ou "" s'il n'y a rien."""
    resultat = _chemin(donnees, service["liste"]) if service["liste"] else donnees
    if resultat in (None, "", [], {}):
        return ""
    limite = service.get("limite", 3)
    if isinstance(resultat, list):
        elements = resultat[-limite:] if service.get("fin") else resultat[:limite]
    else:
        elements = [resultat]
    return "\n".join(filter(None, (_une_ligne(e, service["champs"], service.get("valeur_max", VALEUR_MAX)) for e in elements)))[:SORTIE_MAX]


def _lire_atom(texte):
    racine = ET.fromstring(texte)
    lignes = []
    for entree in racine.findall(f"{ATOM}entry")[:3]:
        titre = " ".join((entree.findtext(f"{ATOM}title") or "").split())
        date = (entree.findtext(f"{ATOM}published") or "")[:4]
        lignes.append(f"titre : {titre} ; annee : {date} ; lien : {entree.findtext(f'{ATOM}id')}")
    return "\n".join(lignes)


def _lieu(nom, client):
    """Coordonnees d'un lieu. Arrondies : le service n'apprend pas ton adresse exacte."""
    reponse = client.get("https://geocoding-api.open-meteo.com/v1/search",
                         params={"name": nom, "count": 1, "language": "fr"})
    reponse.raise_for_status()
    premier = (reponse.json().get("results") or [None])[0]
    if premier is None:
        return None
    return anonymat.arrondir(premier["latitude"]), anonymat.arrondir(premier["longitude"])


def _suggestion(service, anonyme):
    noms = [SERVICES[s]["nom"] for s in service.get("secours", ()) if s in SERVICES and SERVICES[s]["nom"] != service["nom"]]
    if noms:
        return f"Je te propose d'essayer {' ou '.join(dict.fromkeys(noms))} à la place."
    if anonyme:
        return "Tu peux réessayer, ou passer le curseur sur Gemma pour une connexion directe."
    return "Je peux chercher l'information sur le web à la place, si tu veux."


def _echec(service, explication, anonyme):
    return ReponseDirecte(f"{explication}. {_suggestion(service, anonyme)}")


def _adresse(service, recherche, client):
    annee = dt.date.today().year
    url = service["url"].replace("{annee}", str(annee)).replace("{annee_passee}", str(annee - 1))
    if "{lat}" in url:
        lieu = _lieu(recherche, client)
        if lieu is None:
            return None
        url = url.replace("{lat}", str(lieu[0])).replace("{lon}", str(lieu[1]))
    # Le / des formes « artiste/titre », le : d'un verset et d'un fuseau restent lisibles pour le service.
    return url.replace("{q}", quote(recherche, safe="/:,")) if "{q}" in url else url


def _preparer(service, recherche):
    filtre = service.get("filtre")
    return recherche.upper() if filtre == "majuscules" else recherche.lower() if filtre == "minuscules" else recherche


def _ferme(donnees):
    """Le service repond normalement, mais pour annoncer sa propre fermeture."""
    return isinstance(donnees, dict) and donnees.get("success") is False and bool(donnees.get("errors"))


def _appeler(service, url, recherche, client):
    if service.get("en_tete_outil"):
        # Wikipedia et MangaDex refusent les faux navigateurs : client decrit, sans rien sur toi.
        return client.get(url, headers={"User-Agent": "PersonalAssistant/1.0 (voice assistant)"})
    if service.get("corps"):
        corps = service["corps"].replace("{q}", json.dumps(recherche, ensure_ascii=False)[1:-1])
        return client.post(url, content=corps.encode("utf-8"), headers={"Content-Type": "application/json"})
    return client.get(url)


def interroger(ident, recherche="", anonyme=None):
    """Texte du resultat. Tout echec est une ReponseDirecte, a dire telle quelle."""
    service = SERVICES.get(str(ident or "").strip().lower())
    if service is None:
        return ReponseDirecte("Je ne connais pas ce service. Je peux chercher sur le web à la place.")
    recherche = " ".join(str(recherche or "").split())
    if ("{q}" in service["url"] or "{lat}" in service["url"] or service.get("corps")) and not recherche:
        return ReponseDirecte(f"Dis-moi ce que je dois chercher sur {service['nom']}.")
    anonyme = anonymat.actif() if anonyme is None else anonyme
    if anonyme:
        if service.get("identite"):
            return ReponseDirecte(f"{service['nom']} a besoin d'un identifiant qui te désigne, alors je ne l'utilise pas en "
                                  "mode local. Passe le curseur sur Gemma si tu acceptes de l'envoyer.")
        recherche, retires = anonymat.nettoyer(recherche)
        if retires:
            LOG.info("anonymat : retire de la requete vers %s : %s", service["nom"], ", ".join(retires))
        if not recherche and "{q}" in service["url"]:
            return ReponseDirecte("Ta demande ne contenait que des données personnelles, je ne l'ai pas envoyée.")
        pret, raison = anonymat.assurer_tor()
        if not pret:
            return ReponseDirecte(f"Je n'ai rien envoyé, car je ne peux pas te garder anonyme : {raison}. "
                                  "Relance Docker, ou passe le curseur sur Gemma pour une connexion directe.")
    recherche = _preparer(service, recherche)
    try:
        with anonymat.client(anonyme=anonyme) as client:
            url = _adresse(service, recherche, client)
            if url is None:
                return ReponseDirecte(f"Je ne trouve pas le lieu « {recherche} ».")
            reponse = _appeler(service, url, recherche, client)
        if reponse.status_code == 404 and service.get("cle_404"):
            return ReponseDirecte(f"{service['nom']} ne trouve rien pour « {recherche} ».")
        if reponse.status_code >= 400:
            LOG.warning("api %s : HTTP %s", service["nom"], reponse.status_code)
            return _echec(service, explication_statut(service["nom"], reponse.status_code, anonyme), anonyme)
        if service.get("format") == "texte":
            texte = reponse.text.strip()[:SORTIE_MAX]
        elif service.get("format") == "atom":
            texte = _lire_atom(reponse.text)
        else:
            donnees = reponse.json()
            if _ferme(donnees):
                return _echec(service, explication_statut(service["nom"], 410, anonyme), anonyme)
            texte = mettre_en_forme(service, donnees)
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, ET.ParseError) as erreur:
        LOG.warning("api %s : %s", service["nom"], type(erreur).__name__)
        return _echec(service, explication_exception(service["nom"], erreur, anonyme), anonyme)
    return texte or ReponseDirecte(f"{service['nom']} n'a rien trouvé pour « {recherche} »." if recherche
                                   else f"{service['nom']} n'a rien à me donner pour l'instant.")
