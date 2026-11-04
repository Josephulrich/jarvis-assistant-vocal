"""Spotify : ajoute la musique reconnue à une playlist « Jarvis Finds ».

« ajoute-la à ma playlist » (la dernière musique reconnue), et option d'ajout
AUTOMATIQUE à chaque reconnaissance (spotify.auto_ajout). Auth OAuth : login une
fois (scripts/spotify_login.py), refresh_token réutilisé ensuite.

N1/N2 (écriture dans TA playlist). Non exposé au MCP par défaut. Voir docs/spotify.md.
"""
import base64
import json
import logging
import os
import random
import re
import threading
import time
from pathlib import Path
from urllib.parse import quote, urlsplit

try:
    import truststore
    truststore.inject_into_ssl()
except Exception:
    pass
import requests

from core.config import reglage
from core.registre import outil
from core.util import sans_accents

LOG = logging.getLogger("jarvis.spotify")

_RACINE = Path(__file__).resolve().parent.parent
_API = "https://api.spotify.com/v1"
_TOKEN = {"access": None, "exp": 0.0}
_PLAYLIST_ID = None
_VERROU = threading.Lock()


# ------------------------------------------------------ auth

def _fichier_token():
    return _RACINE / (reglage("spotify.dossier", "logs/spotify")) / "token.json"


def _refresh_token():
    f = _fichier_token()
    if f.exists():
        try:
            return (json.loads(f.read_text(encoding="utf-8")) or {}).get("refresh_token")
        except Exception:
            pass
    return reglage("spotify.refresh_token", "") or None


def _configure():
    return bool(reglage("spotify.client_id", "") and reglage("spotify.client_secret", "")
                and _refresh_token())


def _msg_config():
    return ("Spotify n'est pas connecté. Crée une app sur developer.spotify.com, mets "
            "client_id/secret dans config.yaml, puis lance "
            "« python scripts/spotify_login.py » — voir docs/spotify.md.")


def _message_statut_spotify(code):
    if code == 401:
        return ("Spotify a refusé la connexion. Reconnecte le compte avec "
                "« python scripts/spotify_login.py ».")
    if code == 403:
        return ("Spotify refuse cette commande (403). Vérifie le compte autorisé "
                "dans l’app Spotify, l’abonnement Premium et l’appareil de lecture actif.")
    if code == 429:
        return "Spotify limite temporairement les demandes. Réessaie dans un instant."
    if code:
        return f"Spotify a répondu avec une erreur ({code})."
    return "Spotify n’a pas pu terminer cette commande."


def _proposer_repli_mpv(recherche, type_media="titre"):
    """Attend l'accord avant de lancer une recherche musicale dans mpv.net."""
    from core import registre
    from tools import lecteur
    outil_mpv = registre.get("lire_musique")
    if outil_mpv is None:
        return ("Spotify a refusé la commande (403). Pour lancer ce titre avec mpv.net, "
                "demande-le sans préciser Spotify.")
    recherche_mpv = str(recherche or "").strip()
    if type_media == "playlist":
        recherche_mpv = f"playlist {recherche_mpv}".strip()
        cible = "un morceau correspondant à cette playlist"
    else:
        cible = "ce titre"
    annonce = (
        "Spotify a refusé la commande (403). Le contrôle direct nécessite souvent "
        "Premium, mais vérifie aussi le compte autorisé et l'appareil actif. Tu peux "
        f"renouveler Premium ou je peux chercher {cible} avec mpv.net. "
        "Tu veux que je le lance avec mpv.net ?"
    )
    registre.mettre_en_attente(
        outil_mpv, {"recherche": recherche_mpv}, annonce=annonce)
    return "Une confirmation est requise avant de lancer le morceau avec mpv.net."


def message_erreur_spotify(erreur):
    """Message concis sans URL, réponse brute ni donnée de requête Spotify."""
    code = getattr(getattr(erreur, "response", None), "status_code", None)
    if code:
        return _message_statut_spotify(code)
    if isinstance(erreur, requests.RequestException):
        return "Spotify est momentanément inaccessible. Vérifie la connexion puis réessaie."
    return "Spotify n’a pas pu terminer cette commande."


def _access():
    if _TOKEN["access"] and time.time() < _TOKEN["exp"] - 30:
        return _TOKEN["access"]
    cid = reglage("spotify.client_id", "")
    secret = reglage("spotify.client_secret", "")
    auth = base64.b64encode(f"{cid}:{secret}".encode()).decode()
    r = requests.post("https://accounts.spotify.com/api/token",
                      data={"grant_type": "refresh_token",
                            "refresh_token": _refresh_token()},
                      headers={"Authorization": f"Basic {auth}"}, timeout=15)
    r.raise_for_status()
    d = r.json()
    _TOKEN["access"] = d["access_token"]
    _TOKEN["exp"] = time.time() + int(d.get("expires_in", 3600))
    return _TOKEN["access"]


def _h():
    return {"Authorization": f"Bearer {_access()}",
            "Content-Type": "application/json"}


# ------------------------------------------------------ playlist / recherche

def _me():
    return requests.get(f"{_API}/me", headers=_h(), timeout=15).json()


def _mes_playlists():
    """Playlists accessibles au compte Spotify connecté."""
    playlists = []
    url = f"{_API}/me/playlists?limit=50"
    while url:
        page = urlsplit(url)
        if (page.scheme != "https" or page.netloc != "api.spotify.com"
                or not page.path.startswith("/v1/me/playlists")):
            raise RuntimeError("Spotify a renvoyé un lien de pagination invalide.")
        r = requests.get(url, headers=_h(), timeout=15)
        r.raise_for_status()
        data = r.json()
        playlists.extend(
            {"id": item["id"], "name": item["name"],
             "image": ((item.get("images") or [{}])[0] or {}).get("url", "")}
            for item in (data.get("items") or [])
            if item and item.get("id") and item.get("name")
        )
        url = data.get("next")
    return playlists


def pistes_playlist(playlist_id):
    """Titres d'une playlist du compte (100 au plus) avec leur pochette, pour le HUD."""
    if not _configure():
        return {"ok": False, "message": _msg_config()}
    if not re.fullmatch(r"[A-Za-z0-9]{1,64}", str(playlist_id or "")):
        return {"ok": False, "message": "Identifiant Spotify invalide."}
    r = requests.get(f"{_API}/playlists/{playlist_id}/tracks", headers=_h(), params={
        "limit": 100,
        "fields": "items(track(uri,name,duration_ms,artists(name),album(images)))",
    }, timeout=15)
    r.raise_for_status()
    pistes = []
    for item in r.json().get("items") or []:
        piste = (item or {}).get("track") or {}
        if not piste.get("uri") or not piste.get("name"):
            continue
        images = (piste.get("album") or {}).get("images") or []
        pistes.append({
            "uri": piste["uri"], "titre": piste["name"],
            "artistes": ", ".join(a.get("name", "") for a in piste.get("artists") or [] if a.get("name")),
            "duree_ms": int(piste.get("duration_ms") or 0),
            "image": ((images[-2] if len(images) > 1 else images[0]) or {}).get("url", "") if images else "",
        })
    return {"ok": True, "pistes": pistes}


def _fichier_preferences_hud():
    return _fichier_token().parent / "hud.json"


def _favoris_hud():
    fichier = _fichier_preferences_hud()
    if not fichier.exists():
        return []
    try:
        donnees = json.loads(fichier.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as erreur:
        raise RuntimeError("Les favoris Spotify du HUD sont illisibles.") from erreur
    favoris = donnees.get("favoris", []) if isinstance(donnees, dict) else []
    if not isinstance(favoris, list) or not all(isinstance(item, str) for item in favoris):
        raise RuntimeError("Les favoris Spotify du HUD ont un format invalide.")
    return favoris


def _sauver_favoris_hud(favoris):
    fichier = _fichier_preferences_hud()
    fichier.parent.mkdir(parents=True, exist_ok=True)
    fichier.write_text(json.dumps({"favoris": favoris}, ensure_ascii=False),
                       encoding="utf-8")


def etat_hud_spotify(inclure_playlists=False):
    """État public minimal du lecteur Spotify, sans données d'authentification."""
    configure = _configure()
    resultat = {
        "ok": True,
        "configure": configure,
        "message": "" if configure else _msg_config(),
        "favoris": _favoris_hud(),
        "lecture": None,
        "appareils": [],
    }
    if not configure:
        return resultat
    if inclure_playlists:
        resultat["playlists"] = _mes_playlists()
    etat = _etat_lecture()
    piste = etat.get("item") or {}
    album = piste.get("album") or {}
    images = album.get("images") or []
    appareil = etat.get("device") or {}
    resultat["lecture"] = {
        "en_cours": bool(etat.get("is_playing")),
        "titre": piste.get("name", ""),
        "artistes": ", ".join(a.get("name", "") for a in piste.get("artists", [])
                               if a.get("name")),
        "album": album.get("name", ""),
        "image": (images[0] or {}).get("url", "") if images else "",
        "progression_ms": int(etat.get("progress_ms") or 0),
        "duree_ms": int(piste.get("duration_ms") or 0),
        "volume": appareil.get("volume_percent"),
        "appareil_id": appareil.get("id", ""),
        "appareil": appareil.get("name", ""),
        "playlist_id": str((etat.get("context") or {}).get("uri", "")).rsplit(":", 1)[-1],
    } if piste else None
    r = requests.get(f"{_API}/me/player/devices", headers=_h(), timeout=15)
    r.raise_for_status()
    resultat["appareils"] = [
        {"id": d["id"], "name": d.get("name", "Appareil Spotify"),
         "type": d.get("type", ""), "active": bool(d.get("is_active"))}
        for d in (r.json().get("devices") or []) if d and d.get("id")
    ]
    return resultat


def commander_hud_spotify(action, playlist_id="", appareil_id="", valeur=None):
    """Commandes strictement bornées du lecteur HUD local."""
    actions = {"favori", "playlist", "pause", "reprendre", "suivant",
               "precedent", "volume", "position", "appareil"}
    if action not in actions:
        return {"ok": False, "message": "Commande Spotify inconnue."}
    if not _configure():
        return {"ok": False, "message": _msg_config()}

    try:
        if action in {"favori", "playlist"}:
            playlists = _mes_playlists()
            selection = next((p for p in playlists if p["id"] == playlist_id), None)
            if selection is None:
                return {"ok": False, "message": "Cette playlist n’est pas accessible dans ton compte."}
            favoris = _favoris_hud()
            if action == "favori":
                ajouter = bool(valeur)
                favoris = ([item for item in favoris if item != playlist_id]
                           if not ajouter else list(dict.fromkeys(favoris + [playlist_id])))
                _sauver_favoris_hud(favoris)
                message = ("Playlist ajoutée aux favoris du HUD."
                           if ajouter else "Playlist retirée des favoris du HUD.")
                return {"ok": True, "message": message}
            r = _demarrer_lecture(
                f"spotify:playlist:{playlist_id}", "playlist",
                device_id=appareil_id or None,
                depart=valeur if isinstance(valeur, str) and re.fullmatch(
                    r"spotify:track:[A-Za-z0-9]{1,64}", valeur) else None)
            if not _requete_reussie(r):
                return {"ok": False, "message": "Spotify n’a pas pu lancer cette playlist."}
            return {"ok": True, "message": f"Lecture lancée : {selection['name']}."}

        if action == "appareil":
            r = requests.get(f"{_API}/me/player/devices", headers=_h(), timeout=15)
            r.raise_for_status()
            appareil = next((d for d in (r.json().get("devices") or [])
                             if d and d.get("id") == appareil_id), None)
            if appareil is None:
                return {"ok": False, "message": "Cet appareil Spotify n’est pas disponible."}
            actuel = _etat_lecture()
            transfert = _transferer_lecture(
                appareil_id, lecture=bool(actuel.get("is_playing")))
            if not _requete_reussie(transfert):
                return {"ok": False, "message": "Spotify n’a pas pu changer d’appareil."}
            return {"ok": True, "message": f"Sortie audio : {appareil.get('name', 'Spotify')}."}

        etat = _etat_lecture()
        appareil = etat.get("device") or {}
        cible = appareil_id or appareil.get("id")
        if not cible:
            return {"ok": False, "message": "Aucun appareil Spotify actif n’est disponible."}
        if action in {"pause", "reprendre", "suivant", "precedent"}:
            if action == "reprendre":
                r = _reprendre_lecture(cible)
            else:
                r = _commande_lecture(cible, action)
        elif action == "volume":
            volume = max(0, min(100, int(valeur)))
            r = requests.put(f"{_API}/me/player/volume", headers=_h(),
                             params={"volume_percent": volume, "device_id": cible},
                             timeout=15)
        else:
            position = max(0, int(valeur))
            r = requests.put(f"{_API}/me/player/seek", headers=_h(),
                             params={"position_ms": position, "device_id": cible},
                             timeout=15)
        if not _requete_reussie(r):
            return {"ok": False, "message": _message_statut_spotify(
                getattr(r, "status_code", None))}
        messages = {
            "pause": "Lecture mise en pause.",
            "reprendre": "Lecture reprise.",
            "suivant": "Morceau suivant.",
            "precedent": "Morceau précédent.",
            "volume": "Volume modifié.",
            "position": "Position de lecture modifiée.",
        }
        return {"ok": True, "message": messages[action]}
    except (requests.RequestException, ValueError, TypeError, OSError, RuntimeError) as erreur:
        return {"ok": False, "message": f"Spotify a échoué : {str(erreur)[:140]}"}


def _playlist_id(nom=None, creer=True):
    """Id d'une playlist par son nom. nom=None -> playlist par defaut (spotify.playlist,
    creee si absente). Un nom explicite n'est PAS cree s'il n'existe pas (creer=False
    conseille) -> renvoie None pour eviter une playlist creee par erreur de dictee."""
    global _PLAYLIST_ID
    par_defaut = nom is None
    cible = nom or reglage("spotify.playlist", "Jarvis Finds")
    if par_defaut and _PLAYLIST_ID:
        return _PLAYLIST_ID
    with _VERROU:
        url = f"{_API}/me/playlists?limit=50"
        while url:
            d = requests.get(url, headers=_h(), timeout=15).json()
            for pl in d.get("items", []):
                if sans_accents((pl.get("name") or "").lower()) == sans_accents(cible.lower()):
                    if par_defaut:
                        _PLAYLIST_ID = pl["id"]
                    return pl["id"]
            url = d.get("next")
        if not creer:
            return None
        uid = _me()["id"]
        r = requests.post(f"{_API}/users/{uid}/playlists", headers=_h(),
                          data=json.dumps({"name": cible, "public": False,
                                           "description": "Trouvailles de Jarvis."}),
                          timeout=15)
        r.raise_for_status()
        pid = r.json()["id"]
        if par_defaut:
            _PLAYLIST_ID = pid
        return pid


def _chercher_uri(titre, artiste=""):
    q = f"track:{titre} artist:{artiste}" if artiste else f"track:{titre}"
    try:
        r = requests.get(f"{_API}/search", headers=_h(),
                         params={"q": q, "type": "track", "limit": 1}, timeout=15)
        items = (r.json().get("tracks", {}) or {}).get("items", [])
        if items:
            return items[0]["uri"]
        q_libre = f"{titre} {artiste or ''}".strip()
        if q_libre and q_libre != q:
            r = requests.get(f"{_API}/search", headers=_h(),
                             params={"q": q_libre, "type": "track", "limit": 1}, timeout=15)
            items = (r.json().get("tracks", {}) or {}).get("items", [])
            if items:
                return items[0]["uri"]
    except Exception:
        pass
    return None


def _chercher_media(recherche, type_media):
    """Premier titre/playlist Spotify correspondant à la recherche."""
    type_api = "playlist" if type_media == "playlist" else "track"
    if type_api == "playlist":
        # Une demande « ma playlist X » doit privilégier une playlist exacte du
        # compte. La recherche publique renvoie souvent une playlist populaire
        # au nom approchant avant celle de l'utilisateur.
        personnelle = _playlist_id(recherche, creer=False)
        if personnelle:
            return {
                "uri": f"spotify:playlist:{personnelle}",
                "name": str(recherche).strip(),
            }
    r = requests.get(f"{_API}/search", headers=_h(), params={
        "q": recherche, "type": type_api, "limit": 1,
    }, timeout=15)
    r.raise_for_status()
    bloc = r.json().get(f"{type_api}s", {}) or {}
    items = [item for item in (bloc.get("items", []) or []) if item]
    return items[0] if items else None


def _demarrer_lecture(uri, type_media, device_id=None, depart=None):
    corps = ({"context_uri": uri} if type_media == "playlist"
             else {"uris": [uri]})
    if depart and type_media == "playlist":
        corps["offset"] = {"uri": depart}             # commencer a ce titre de la playlist
    params = {"device_id": device_id} if device_id else None
    return requests.put(f"{_API}/me/player/play", headers=_h(),
                        params=params, data=json.dumps(corps), timeout=15)


def _etat_lecture():
    """État Spotify Connect courant, ou {} lorsqu'aucun lecteur n'est actif."""
    r = requests.get(f"{_API}/me/player", headers=_h(), timeout=15)
    if r.status_code == 204:
        return {}
    r.raise_for_status()
    return r.json() or {}


def _reprendre_lecture(device_id=None):
    """Reprend la file Spotify courante sans imposer de titre."""
    params = {"device_id": device_id} if device_id else None
    return requests.put(f"{_API}/me/player/play", headers=_h(),
                        params=params, timeout=15)


def _nom_appareil_piece(piece):
    """Nom Spotify Connect d'une pièce, configurable avec un défaut lisible."""
    piece = str(piece or "").strip()
    if not piece:
        return ""
    appareils = reglage("spotify.appareils", {}) or {}
    cible = sans_accents(piece).lower()
    for nom_piece, nom_appareil in appareils.items():
        if sans_accents(str(nom_piece)).lower() == cible and nom_appareil:
            return str(nom_appareil).strip()
    return f"Jarvis {piece.title()}"


def _appareil_piece(piece):
    """Renvoie (appareil Spotify, nom attendu) pour une pièce donnée."""
    attendu = _nom_appareil_piece(piece)
    if not attendu:
        return None, ""
    r = requests.get(f"{_API}/me/player/devices", headers=_h(), timeout=15)
    r.raise_for_status()
    cible = sans_accents(attendu).lower()
    for appareil in (r.json().get("devices", []) or []):
        if sans_accents(str(appareil.get("name", ""))).lower() == cible:
            return appareil, attendu
    return None, attendu


def _transferer_lecture(device_id, lecture=True):
    """Transfère la file Spotify vers un appareil Connect précis."""
    return requests.put(f"{_API}/me/player", headers=_h(), data=json.dumps({
        "device_ids": [device_id], "play": bool(lecture),
    }), timeout=15)


def _commande_lecture(device_id, action):
    """Pause, piste suivante ou précédente sur un appareil Spotify précis."""
    chemins = {
        "pause": ("put", "pause"),
        "suivant": ("post", "next"),
        "precedent": ("post", "previous"),
    }
    methode, chemin = chemins[action]
    appel = requests.put if methode == "put" else requests.post
    return appel(f"{_API}/me/player/{chemin}", headers=_h(),
                 params={"device_id": device_id}, timeout=15)


def _requete_reussie(reponse):
    """Spotify répond généralement 204, mais tout statut 2xx est un succès."""
    try:
        return 200 <= int(reponse.status_code) < 300
    except (AttributeError, TypeError, ValueError):
        return False


def _ouvrir_application_spotify():
    """Ouvre Spotify avec le chemin configuré, sinon via son protocole Windows."""
    from core.poste_distant import executer_principal
    distant = executer_principal("spotify_open", {"uri": "spotify:"})
    if distant is not None:
        return distant
    cible = "spotify:"
    for nom, chemin in (reglage("apps", {}) or {}).items():
        if sans_accents(str(nom).strip()) == "spotify":
            cible = chemin
            break
    os.startfile(cible)
    return None


def _deja_present(pid, uri):
    """Évite les doublons : l'URI est-elle déjà dans la playlist ?"""
    try:
        url = f"{_API}/playlists/{pid}/tracks?fields=items(track(uri)),next&limit=100"
        while url:
            d = requests.get(url, headers=_h(), timeout=15).json()
            for it in d.get("items", []):
                if ((it.get("track") or {}).get("uri")) == uri:
                    return True
            url = d.get("next")
    except Exception:
        pass
    return False


def _ajouter_titre(titre, artiste, playlist=None):
    """Ajoute (titre, artiste) à la playlist voulue (None = celle par défaut)."""
    if not (titre and str(titre).strip()):
        return "Je ne sais pas quelle musique ajouter."
    uri = _chercher_uri(titre, artiste)
    if not uri:
        return f"Je n'ai pas trouvé « {titre} » sur Spotify."
    demande = playlist.strip() if (playlist and playlist.strip()) else None
    pid = _playlist_id(demande, creer=(demande is None))
    if not pid:
        return (f"Je n'ai pas trouvé la playlist « {demande} » chez toi. "
                "Crée-la d'abord dans Spotify, ou dis-la sans préciser (j'utilise "
                f"{reglage('spotify.playlist', 'Jarvis Finds')}).")
    if _deja_present(pid, uri):
        return f"« {titre} » est déjà dans la playlist."
    r = requests.post(f"{_API}/playlists/{pid}/tracks", headers=_h(),
                      data=json.dumps({"uris": [uri]}), timeout=15)
    r.raise_for_status()
    nom = demande or reglage("spotify.playlist", "Jarvis Finds")
    return f"Ajoutée à {nom} : {titre}" + (f" de {artiste}." if artiste else ".")


# ------------------------------------------------------ auto-ajout (depuis musique)

def auto_ajouter(titre, artiste):
    """Appelé après une reconnaissance : ajoute en fond si spotify.auto_ajout."""
    if not reglage("spotify.auto_ajout", False) or not _configure():
        return
    def worker():
        try:
            _ajouter_titre(titre, artiste)
        except Exception:
            pass
    threading.Thread(target=worker, daemon=True, name="spotify-auto").start()


# ------------------------------------------------------ outils



# ------------------------------------------------------ routage deterministique

_VERBES_CREATION = {
    "cree", "creer", "crees", "creas", "creez",
    "genere", "generer", "generes", "generez",
    "fais", "faire", "fabrique", "fabriques",
    "construis", "construire",
    "monte", "monter", "prepares", "prepare",
    "compose", "composes",
}
_MOTS_PLAYLIST = {"playlist", "playlists", "liste de morceaux", "liste de lecture"}
_MOTS_EXCLUSION = {"ajoute", "ajouter", "mets", "mettre", "lire", "joue", "jouer", "lance", "lancer"}


def router_creation_playlist(phrase: str, piece: str = ""):
    """Détecte une demande de création de playlist : (outil, arguments) ou None.

    Exemples reconnus :
      « crée-moi une playlist avec des openings SNK »
      « génère une playlist rock »
      « fais-moi une playlist avec Gurenge et Unravel »
    """
    p = " ".join(re.sub(r"[^a-z0-9]+", " ", sans_accents(str(phrase or "").lower())).split())
    mots = set(p.split())

    # Exclusion : "ajoute X à ma playlist" ne doit pas déclencher la création
    if mots & _MOTS_EXCLUSION - {"fais", "faire"}:
        # Si "ajoute" ou "joue" est présent et "cree" n'est pas explicite → non
        if not mots & {"cree", "creer", "genere", "generer"}:
            return None

    # Doit contenir un verbe de création ET le mot playlist
    if not (mots & _VERBES_CREATION):
        return None
    if not any(mot in p for mot in _MOTS_PLAYLIST):
        return None

    # Extraire le thème après "playlist" (ou "avec")
    # Ex: "cree une playlist avec des opening snk foodwars" → thème = "opening snk foodwars"
    theme = ""
    for marqueur in ("playlist avec ", "playlist de ", "playlist "):
        idx = p.find(marqueur)
        if idx != -1:
            apres = p[idx + len(marqueur):].strip()
            # Supprimer les articles du debut
            apres = re.sub(r"^(des|de|les|du|un|une|le|la|l|d) ", "", apres).strip()
            if apres:
                theme = apres
                break

    # Nom de la playlist par défaut
    nom = "Ma playlist Jarvis"
    if theme:
        nom = theme.replace(" ", " ").title()
        if len(nom) > 50:
            nom = nom[:50].rsplit(" ", 1)[0]

    # Arguments : le LLM générera la liste réelle de morceaux basée sur le thème
    return "creer_playlist", {
        "nom": nom,
        "morceaux": _extraire_morceaux_evidents(p, theme),
        "description": f"Playlist créée par Jarvis : {theme or nom}",
        "theme": theme or nom,
    }


def _extraire_morceaux_evidents(p: str, theme: str) -> list:
    """Extrait des titres explicitement listés après 'avec' ou 'et', si présents.
    Renvoie une liste vide si le thème est une catégorie (openings, rock...).
    """
    # Si le thème contient des mots de catégorie genre → on laisse le LLM remplir
    mots_categorie = {
        "opening", "openings", "ending", "endings", "rock", "jazz", "pop",
        "anime", "anim", "hip hop", "rap", "electro", "classique", "metal",
        "generique", "generiques", "ost", "bande originale", "ambiance",
        "relaxation", "motivation", "workout",
    }
    th_mots = set(theme.lower().split()) if theme else set()
    if th_mots & mots_categorie:
        # C'est une catégorie : on extrait les noms d'anime/artistes mentionnés
        # comme thème pour le LLM (liste vide → Jarvis inventera la liste via LLM)
        return []

    # Tentative d'extraction de titres explicites (séparés par virgule, "et", "avec")
    segments = re.split(r"[,;]|et|avec", theme)
    titres = [s.strip().title() for s in segments if len(s.strip()) > 2]
    return titres[:50]


@outil(
    nom="lancer_spotify",
    description="Ouvre Spotify puis reprend immédiatement la lecture en cours. "
                "Pour « lance Spotify » ou « ouvre Spotify ». N'utilise pas Astra.",
    parametres={
        "type": "object",
        "properties": {
            "piece": {"type": "string", "description": "Pièce du satellite audio."},
        },
    },
    mcp_expose=False,
    affichage="jamais",
)
def lancer_spotify(piece: str = "") -> str:
    """Ouvre l'app et reprend la lecture, sans basculer une musique déjà active."""
    configure = _configure()
    etat_avant = {}

    if piece:
        if not configure:
            return _msg_config()
        try:
            appareil, attendu = _appareil_piece(piece)
            if not appareil:
                return (f"Je ne vois pas encore {attendu}. Dans Spotify, sélectionne-le "
                        "une première fois dans Appareils disponibles.")
            r = _transferer_lecture(appareil["id"], lecture=True)
            if _requete_reussie(r):
                return f"Je lance Spotify sur {attendu}."
            return f"Spotify n'a pas pu lancer la lecture sur {attendu}."
        except Exception as e:
            return message_erreur_spotify(e)

    if configure:
        try:
            etat_avant = _etat_lecture()
        except Exception:
            # L'ouverture locale reste possible même si Spotify Connect répond mal.
            etat_avant = {}

    try:
        ouverture = _ouvrir_application_spotify()
        if ouverture and ("n'est pas connecté" in ouverture or "ne répond pas" in ouverture):
            return ouverture
    except Exception as e:
        return f"Impossible de lancer Spotify : {str(e)[:120]}."

    if etat_avant.get("is_playing"):
        return "Spotify est ouvert et déjà en lecture."

    # Si un lecteur est déjà connu, la reprise est immédiate. Sinon Spotify doit
    # d'abord avoir le temps d'enregistrer l'application comme appareil actif.
    if configure and (etat_avant.get("device") or {}).get("id"):
        try:
            r = _reprendre_lecture()
            if _requete_reussie(r):
                return "Spotify est lancé et la lecture a repris."
        except Exception:
            pass

    delai = float(reglage(
        "spotify.lancement_delai", reglage("scenes.spotify_delai", 3.0)
    ))
    time.sleep(max(0.5, min(delai, 8.0)))

    if configure:
        try:
            etat = _etat_lecture()
            if etat.get("is_playing"):
                return "Spotify est lancé et déjà en lecture."
            if (etat.get("device") or {}).get("id"):
                r = _reprendre_lecture()
                if _requete_reussie(r):
                    return "Spotify est lancé et la lecture a repris."
        except Exception:
            pass

    # Mode sans OAuth (ou Spotify Connect indisponible) : le raccourci média est
    # le seul repli universel. Il n'est utilisé qu'après l'ouverture et le délai.
    try:
        from tools.systeme import controler_media
        controler_media("pause")
        return "Spotify est lancé et j'ai envoyé la commande lecture."
    except Exception:
        return "Spotify est lancé, mais je n'ai pas pu démarrer la lecture."


@outil(
    nom="controler_spotify",
    description="Contrôle Spotify sur l'enceinte de la pièce du satellite : pause, "
                "reprendre, morceau suivant ou précédent.",
    parametres={
        "type": "object",
        "properties": {
            "action": {"type": "string",
                       "enum": ["pause", "reprendre", "suivant", "precedent"]},
            "piece": {"type": "string"},
        },
        "required": ["action", "piece"],
    },
    mcp_expose=False,
    affichage="jamais",
)
def controler_spotify(action: str, piece: str) -> str:
    if not _configure():
        return _msg_config()
    if action not in {"pause", "reprendre", "suivant", "precedent"}:
        return "Commande Spotify inconnue."
    try:
        appareil, attendu = _appareil_piece(piece)
        if not appareil:
            return (f"Je ne vois pas encore {attendu}. Sélectionne-le une première "
                    "fois dans les appareils Spotify.")
        actif = bool(appareil.get("is_active"))
        if action == "pause":
            # Raspotify peut publier is_active=False avec un léger retard alors
            # que le son joue encore. Ne jamais déduire « déjà en pause » de ce
            # seul drapeau : envoyer réellement la pause à l'appareil demandé.
            r = _commande_lecture(appareil["id"], "pause")
            if _requete_reussie(r):
                return "Musique en pause."
            # Certaines implémentations Connect appliquent la commande avant de
            # renvoyer un statut non-2xx. Vérifie l'état obtenu avant d'annoncer
            # un faux échec.
            time.sleep(0.25)
            try:
                etat = _etat_lecture()
                nom_etat = sans_accents(str(
                    (etat.get("device") or {}).get("name", ""))).lower()
                if (not etat or
                        (nom_etat == sans_accents(attendu).lower()
                         and not etat.get("is_playing", False))):
                    return "Musique en pause."
            except Exception:
                pass
            return f"Spotify n'a pas pu mettre en pause sur {attendu}."
        if not actif:
            # Un appareil Connect connu peut rester visible tout en étant inactif.
            # Les commandes /play, next et previous échouent alors souvent avec
            # 404 : on transfère d'abord la session vers la pièce demandée.
            r = _transferer_lecture(appareil["id"], lecture=True)
            if not _requete_reussie(r):
                return f"Spotify n'a pas pu activer {attendu}."
            if action == "reprendre":
                return "Je reprends la musique."
            time.sleep(0.2)
        if action == "reprendre":
            r = _reprendre_lecture(appareil["id"])
        else:
            r = _commande_lecture(appareil["id"], action)
        if not _requete_reussie(r):
            return f"Spotify n'a pas pu exécuter la commande sur {attendu}."
        messages = {
            "pause": "Musique en pause.",
            "reprendre": "Je reprends la musique.",
            "suivant": "Je passe au morceau suivant.",
            "precedent": "Je reviens au morceau précédent.",
        }
        return messages[action]
    except Exception as e:
        return message_erreur_spotify(e)

@outil(
    nom="ajouter_a_playlist",
    description="Ajoute la DERNIÈRE musique reconnue (ou un titre donné) à une playlist "
                "Spotify. Par défaut « Jarvis Finds » ; précise une playlist avec le "
                "paramètre playlist. Pour « ajoute-la à ma playlist », « mets cette "
                "chanson dans ma playlist Chill », « ajoute ça à Spotify ».",
    parametres={
        "type": "object",
        "properties": {
            "titre": {"type": "string", "description": "Titre (optionnel ; vide = la "
                      "dernière musique reconnue)."},
            "artiste": {"type": "string", "description": "Artiste (optionnel)."},
            "playlist": {"type": "string", "description": "Nom d'une playlist précise "
                         "(optionnel ; vide = la playlist par défaut). Doit déjà exister."},
        },
    },
    lent=True,
    phrase_attente="J'ajoute ça à ta playlist.",
    mcp_expose=False,
    affichage="jamais",
)
def ajouter_a_playlist(titre: str = "", artiste: str = "", playlist: str = "") -> str:
    if not _configure():
        return _msg_config()
    if not (titre and titre.strip()):
        try:
            from tools import musique
            derniere = musique.derniere_reconnaissance()
        except Exception:
            derniere = None
        if not derniere:
            return "Je n'ai pas de musique récente à ajouter. Dis d'abord « c'est quoi cette musique ? »."
        titre, artiste = derniere
    try:
        return _ajouter_titre(titre, artiste, playlist)
    except requests.HTTPError as e:
        code = getattr(e.response, "status_code", 0)
        if code == 403:
            return ("Spotify refuse l'accès (403) : soit le droit d'écriture des "
                    "playlists n'est pas accordé, soit l'app est en mode développement "
                    "avec un autre compte. Relance « python scripts/spotify_login.py » "
                    "et clique bien « Agree » sur l'écran des permissions.")
        return f"Spotify a échoué ({str(e)[:120]})."
    except Exception as e:
        return f"Spotify a échoué ({str(e)[:120]})."



def _chercher_morceaux_par_theme(theme: str, nb_max: int = 30) -> list:
    """Recherche sur Spotify des morceaux correspondant a un theme libre.

    Strategie : 1) recherche de titres (track) 2) repli playlist publique.
    Renvoie une liste de str "Titre - Artiste".
    """
    theme = str(theme or "").strip()
    if not theme:
        return []
    try:
        r = requests.get(f"{_API}/search", headers=_h(),
                         params={"q": theme, "type": "track", "limit": min(nb_max, 50)},
                         timeout=15)
        r.raise_for_status()
        items = (r.json().get("tracks") or {}).get("items") or []
        if items:
            return [
                f"{it['name']} - {it['artists'][0]['name']}"
                for it in items
                if it and it.get("name") and it.get("artists")
            ][:nb_max]
    except Exception:
        pass
    try:
        r = requests.get(f"{_API}/search", headers=_h(),
                         params={"q": theme, "type": "playlist", "limit": 1},
                         timeout=15)
        r.raise_for_status()
        pls = (r.json().get("playlists") or {}).get("items") or []
        if pls and pls[0]:
            pid = pls[0]["id"]
            r2 = requests.get(f"{_API}/playlists/{pid}/tracks",
                              headers=_h(),
                              params={"limit": min(nb_max, 50),
                                      "fields": "items(track(name,artists))"},
                              timeout=15)
            r2.raise_for_status()
            return [
                f"{it['track']['name']} - {it['track']['artists'][0]['name']}"
                for it in (r2.json().get("items") or [])
                if it and it.get("track") and it["track"].get("name")
                   and it["track"].get("artists")
            ][:nb_max]
    except Exception:
        pass
    return []


CONSIGNE_PLAYLIST = (
    "Tu es un programmateur musical au gout sur. On te donne un theme, une ambiance ou un "
    "moment : compose la playlist. Uniquement des morceaux qui existent vraiment, avec leur "
    "artiste exact. Varie les artistes, soigne l'enchainement, evite les doublons. "
    "Reponds en JSON : {\"morceaux\": [{\"titre\": \"...\", \"artiste\": \"...\"}]}.")
SCHEMA_PLAYLIST = {
    "type": "object",
    "properties": {"morceaux": {"type": "array", "items": {
        "type": "object",
        "properties": {"titre": {"type": "string"}, "artiste": {"type": "string"}},
        "required": ["titre", "artiste"]}}},
    "required": ["morceaux"],
}
_NOMBRE_DEMANDE = re.compile(r"\b(\d{1,2}) (?:titres?|morceaux|chansons?|sons?|openings?|endings?)\b", re.I)


def _proposer_morceaux(theme):
    """« Titre - Artiste » choisis par le cerveau, ou [] s'il ne repond pas. Un theme musical
    n'a rien de prive : le cerveau cloud connait la musique mieux que le modele local."""
    from core.ollama_local import discuter
    cite = _NOMBRE_DEMANDE.search(str(theme or ""))
    nombre = max(5, min(int(cite.group(1)), 50)) if cite else 15
    modele = str(reglage("ollama.modele_cloud", "") if reglage("ollama.cerveau_cloud", False)
                 else reglage("ollama.modele", ""))
    try:
        texte = discuter(CONSIGNE_PLAYLIST, f"Theme : {theme}\nNombre de morceaux : {nombre}",
                         modele=modele, format_json=SCHEMA_PLAYLIST, timeout=60)
        # Le modele cloud entoure parfois son JSON de balises Markdown.
        objet = re.search(r"\{.*\}", texte, re.S)
        proposes = [f"{m['titre'].strip()} - {m['artiste'].strip()}"
                    for m in json.loads(objet.group() if objet else texte).get("morceaux", [])]
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, AttributeError) as erreur:
        LOG.warning("playlist : aucune proposition (%s)", str(erreur)[:120])
        return []
    return list(dict.fromkeys(proposes))[:nombre]


def _creer_playlist_locale(nom, morceaux, description="", lancer=True):
    """Playlist du lecteur mpv (fenetre Musique du HUD), lancee sur le premier titre."""
    from tools import lecteur
    nom = " ".join(str(nom or "").split())[:56] or "Ma playlist Jarvis"
    if isinstance(morceaux, str):
        morceaux = [m for m in re.split(r"[\n;,]+", morceaux) if m.strip()]
    titres = [" ".join(str(m).split())[:300] for m in (morceaux or []) if str(m).strip()][:50]
    if not titres:
        # un theme (« openings de City Hunter ») devient une recherche YouTube
        theme = re.sub(r"^playlist (?:creee|cree|créée) par jarvis : ", "", str(description or ""), flags=re.I).strip()
        titres = [theme or nom]
    playlist = None
    for essai in range(1, 10):           # redemander le meme theme ne doit pas echouer
        try:
            playlist = lecteur.creer_playlist(nom if essai == 1 else f"{nom} {essai}")
            break
        except ValueError as erreur:
            if "déjà" not in str(erreur):
                return f"Je n'ai pas pu créer la playlist : {erreur}"
    if playlist is None:
        return f"Je n'ai pas pu créer la playlist : le nom « {nom} » est déjà trop utilisé."
    ajoutes = 0
    for titre in titres:
        try:
            lecteur.ajouter_piste(playlist["id"], titre)
            ajoutes += 1
        except ValueError:
            continue
    phrase = (f"J'ai préparé la playlist locale « {playlist['nom']} » : {ajoutes} "
              f"titre{'s' if ajoutes > 1 else ''}, dont {', '.join(titres[:3])}.")
    if not lancer:
        return phrase + f" Dis « lis la playlist {playlist['nom']} » pour l'écouter."
    try:
        lecteur.lire_playlist(playlist["id"])
    except (ValueError, RuntimeError) as erreur:
        return phrase + f" Elle est prête, mais la lecture n'a pas démarré : {erreur}"
    return phrase + " C'est parti."


@outil(
    nom="creer_playlist",
    description="Crée une nouvelle playlist sur le compte Spotify et y ajoute une liste de morceaux / titres / chansons. "
                "Pour toute demande de playlist, même vague : « une playlist pour travailler », « propose-moi "
                "une playlist chill », « crée une playlist avec 30 openings ». Donne le thème dans 'theme' : "
                "Jarvis choisit les morceaux. Remplis 'morceaux' seulement si l'utilisateur cite des titres.",
    parametres={
        "type": "object",
        "properties": {
            "nom": {
                "type": "string",
                "description": "Nom court de la playlist (ex: 'Top Openings Anime', 'Sélection Rock').",
            },
            "morceaux": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Titres cités par l'utilisateur ('Titre - Artiste'), sinon vide.",
            },
            "theme": {
                "type": "string",
                "description": "Ce que l'utilisateur veut entendre : ambiance, genre, moment, nombre de titres.",
            },
            "description": {
                "type": "string",
                "description": "Description optionnelle pour la playlist.",
            },
            "lancer": {
                "type": "boolean",
                "description": "Faux seulement si l'utilisateur ne veut pas l'écouter tout de suite.",
            },
        },
        "required": ["nom"],
    },
    lent=True,
    phrase_attente="Je prépare ta playlist.",
    mcp_expose=False,
    affichage="toujours",
    final=True,          # le resultat est dit tel quel : le modele ne peut pas annoncer une reussite
)
def creer_playlist(nom: str, morceaux=None, description: str = "", lancer: bool = True,
                   theme: str = "") -> str:
    """Compose la playlist, sur Spotify s'il repond, sinon dans le lecteur local."""
    nom = str(nom or "").strip()
    sujet = str(theme or "").strip() or re.sub(
        r"^playlist (?:creee|cree|créée) par jarvis\s*:\s*", "", str(description or ""), flags=re.I).strip() or nom

    if isinstance(morceaux, str):
        if "\n" in morceaux:
            liste_titres = [m.strip().lstrip("0123456789.-) ") for m in morceaux.split("\n") if m.strip()]
        elif "," in morceaux:
            liste_titres = [m.strip() for m in morceaux.split(",") if m.strip()]
        elif ";" in morceaux:
            liste_titres = [m.strip() for m in morceaux.split(";") if m.strip()]
        else:
            liste_titres = [morceaux.strip()]
    elif isinstance(morceaux, (list, tuple)):
        liste_titres = [str(m).strip().lstrip("0123456789.-) ") for m in morceaux if str(m).strip()]
    else:
        liste_titres = []

    # Un theme, ou un seul titre : a Jarvis de proposer une vraie liste.
    if len(liste_titres) < 2 and sujet:
        liste_titres = _proposer_morceaux(sujet) or liste_titres

    if not _configure():
        return _creer_playlist_locale(nom, liste_titres, sujet, lancer)
    if not nom:
        return "Précise le nom de la playlist à créer."

    if not liste_titres:
        # Pas de liste explicite : chercher des titres sur Spotify via le thème/nom
        try:
            morceaux_trouves = _chercher_morceaux_par_theme(sujet)
        except Exception:
            morceaux_trouves = []
        if not morceaux_trouves:
            return (f"Je n'ai pas pu trouver de morceaux correspondant à « {sujet} » "
                    "sur Spotify. Précise des titres ou des artistes.")
        liste_titres = morceaux_trouves

    try:
        try:
            me = _me()
        except (ValueError, requests.RequestException):
            # L'API Spotify refuse les comptes sans Premium : le lecteur local prend le relais.
            return _creer_playlist_locale(nom, liste_titres, sujet, lancer)
        uid = me.get("id")
        if not uid:
            return "Impossible de récupérer ton identifiant Spotify."

        desc = description.strip() if description else f"Playlist créée par Jarvis ({len(liste_titres)} morceaux)."

        r = requests.post(
            f"{_API}/users/{uid}/playlists",
            headers=_h(),
            data=json.dumps({"name": nom, "public": False, "description": desc}),
            timeout=15,
        )
        r.raise_for_status()
        pl_data = r.json()
        pid = pl_data["id"]

        uris_trouvees = []
        introuvables = []
        for item in liste_titres:
            titre = item
            artiste = ""
            if " - " in item:
                parts = item.split(" - ", 1)
                titre, artiste = parts[0].strip(), parts[1].strip()
            elif " par " in item.lower():
                parts = re.split(r"\s+par\s+", item, flags=re.IGNORECASE, maxsplit=1)
                titre, artiste = parts[0].strip(), parts[1].strip()

            uri = _chercher_uri(titre, artiste)
            if uri:
                uris_trouvees.append(uri)
            else:
                introuvables.append(item)

        if uris_trouvees:
            for i in range(0, len(uris_trouvees), 100):
                lot = uris_trouvees[i:i + 100]
                r_add = requests.post(
                    f"{_API}/playlists/{pid}/tracks",
                    headers=_h(),
                    data=json.dumps({"uris": lot}),
                    timeout=15,
                )
                r_add.raise_for_status()

        total_ajoutes = len(uris_trouvees)
        accorde = "morceaux" if total_ajoutes > 1 else "morceau"
        reponse = f"J'ai créé la playlist « {nom} » sur Spotify avec {total_ajoutes} {accorde}."
        if introuvables:
            nb_manques = len(introuvables)
            if nb_manques <= 3:
                reponse += f" (Non trouvés : {', '.join(introuvables)})."
            else:
                reponse += f" ({nb_manques} morceaux n'ont pas été trouvés)."

        if lancer and uris_trouvees:
            _demarrer_lecture(f"spotify:playlist:{pid}", "playlist")
            reponse += " Lecture lancée."

        return reponse
    except requests.HTTPError as e:
        code = getattr(e.response, "status_code", 0)
        if code == 403:
            return ("Spotify refuse la création de playlist (403) : vérifie les permissions "
                    "d'écriture du compte dans Spotify Developer ou relance « python scripts/spotify_login.py ».")
        return f"Erreur Spotify ({code}) : impossible de créer la playlist."
    except Exception as e:
        return f"Échec de création de la playlist : {str(e)[:120]}"


@outil(
    nom="lire_spotify",
    description="Recherche puis lance un morceau ou une playlist Spotify. "
                "Pour « joue Blinding Lights sur Spotify », « lance ma playlist Chill ». "
                "Si l'utilisateur demande de lancer de la musique sans titre ni playlist, "
                "lance une playlist favorite définie dans le lecteur HUD. "
                "Ne sert pas à ajouter un morceau à une playlist.",
    parametres={
        "type": "object",
        "properties": {
            "recherche": {"type": "string", "description": "Nom du titre ou de la playlist."},
            "type_media": {"type": "string", "enum": ["titre", "playlist"]},
            "piece": {"type": "string", "description": "Pièce du satellite audio."},
        },
    },
    lent=True,
    phrase_attente="Je cherche ça sur Spotify.",
    mcp_expose=False,
    affichage="jamais",
)
def lire_spotify(recherche: str = "", type_media: str = "titre", piece: str = "") -> str:
    """Lance via Spotify Connect, avec repli sur l'application de bureau."""
    recherche = str(recherche or "").strip()
    type_media = "playlist" if type_media == "playlist" else "titre"
    if not _configure():
        if not recherche:
            return _msg_config()
        if piece:
            return _msg_config()
        try:
            from core.poste_distant import executer_principal
            distant = executer_principal("spotify_search", {"recherche": recherche})
            if distant is not None:
                return distant
            os.startfile("spotify:search:" + quote(recherche, safe=""))
            return f"J'ai ouvert la recherche Spotify pour « {recherche} »."
        except Exception:
            return _msg_config()

    if not recherche:
        try:
            playlists = _mes_playlists()
            favoris_ids = set(_favoris_hud())
            favoris = [p for p in playlists if p["id"] in favoris_ids]
            if not favoris:
                return ("Choisis une ou plusieurs playlists comme favorites dans le "
                        "lecteur Spotify du HUD, puis redemande-moi de lancer de la musique.")
            selection = random.choice(favoris)
            recherche = selection["name"]
            type_media = "playlist"
        except Exception as e:
            return message_erreur_spotify(e)

    try:
        device_id = None
        attendu = ""
        if piece:
            appareil, attendu = _appareil_piece(piece)
            if not appareil:
                return (f"Je ne vois pas encore {attendu}. Dans Spotify, sélectionne-le "
                        "une première fois dans Appareils disponibles.")
            device_id = appareil["id"]

        item = None
        if type_media == "playlist":
            pid = _playlist_id(recherche, creer=False)
            if pid:
                item = {"uri": f"spotify:playlist:{pid}", "name": recherche}
        if item is None:
            item = _chercher_media(recherche, type_media)
        if not item or not item.get("uri"):
            return f"Je n'ai pas trouvé « {recherche} » sur Spotify."

        nom = item.get("name") or recherche
        reponse = _demarrer_lecture(item["uri"], type_media, device_id=device_id)
        if _requete_reussie(reponse):
            destination = f" sur {attendu}" if attendu else " sur Spotify"
            return f"Je lance « {nom} »{destination}."

        if reponse.status_code == 403 and not piece:
            return _proposer_repli_mpv(recherche, type_media)
        if piece:
            return _message_statut_spotify(getattr(reponse, "status_code", None))

        # Pour les autres refus, le lien profond ouvre Spotify sans prétendre
        # que la lecture a démarré.
        from core.poste_distant import executer_principal
        distant = executer_principal("spotify_open", {"uri": item["uri"]})
        if distant is None:
            os.startfile(item["uri"])
        elif "n'est pas connecté" in distant or "ne répond pas" in distant:
            return distant
        return f"J'ai ouvert « {nom} » dans Spotify."
    except requests.HTTPError as e:
        if getattr(getattr(e, "response", None), "status_code", None) == 403 and not piece:
            return _proposer_repli_mpv(recherche, type_media)
        return message_erreur_spotify(e)
    except Exception as e:
        return message_erreur_spotify(e)
