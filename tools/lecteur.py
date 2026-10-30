"""Lecteur musical : recherche YouTube avec yt-dlp, lecture en arriere-plan avec mpv.net.

Chaine : recherche -> yt-dlp (titre + adresse de la video) -> mpv.net (fenetre reduite,
audio seul) -> confirmation par le canal de commande de mpv (IPC, named pipe Windows).
Jarvis ne dit « c'est lance » qu'une fois la lecture REELLEMENT demarree ; sinon il
rapporte l'erreur reelle (lue dans logs/mpv.log).

La voix de Jarvis ne passe jamais par ici : Piper joue directement sur la carte son.

Config (config.yaml, section lecteur) : mpvnet, ytdlp (chemins, vides = detection),
volume, fenetre (reduite | visible), recherche_defaut, delai_confirmation.
"""
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from core.config import reglage
from core.registre import outil
from core.util import sans_accents

LOG = logging.getLogger("jarvis.lecteur")

RACINE = Path(__file__).resolve().parent.parent
PIPE = r"\\.\pipe\jarvis-mpv"
JOURNAL_MPV = RACINE / "logs" / "mpv.log"
FICHIER_PLAYLISTS = RACINE / "logs" / "mpv" / "playlists.json"

_MPVNET = (r"%LOCALAPPDATA%\Programs\mpv.net\mpvnet.exe",
           r"%ProgramFiles%\mpv.net\mpvnet.exe")
_YTDLP = (r"%LOCALAPPDATA%\Microsoft\WinGet\Links\yt-dlp.exe",
          r"%LOCALAPPDATA%\Programs\mpv.net\yt-dlp.exe")

_ETAT = {
    "processus": None, "titre": "", "url": "", "recherche": "",
    "surveillance": None, "playlist_id": None, "playlist_nom": "",
    "playlist_pistes": [], "playlist_index": -1, "piste_id": None,
}
_VERROU = threading.Lock()
_VERROU_PLAYLISTS = threading.RLock()


def _playlists_vides():
    return [
        {"id": "favoris", "nom": "Favoris", "pistes": []},
        {"id": "travail", "nom": "Travail", "pistes": []},
    ]


def _valider_recherche(recherche):
    recherche = " ".join(str(recherche or "").split())
    if not recherche or len(recherche) > 300:
        raise ValueError("Saisis une recherche musicale de 1 à 300 caractères.")
    return recherche


def _charger_playlists():
    if not FICHIER_PLAYLISTS.exists():
        return _playlists_vides()
    try:
        if FICHIER_PLAYLISTS.stat().st_size > 5 * 1024 * 1024:
            raise ValueError("La bibliothèque mpv dépasse la taille autorisée.")
        contenu = json.loads(FICHIER_PLAYLISTS.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as erreur:
        LOG.exception("Impossible de lire la bibliothèque de playlists mpv.")
        raise RuntimeError("Impossible de lire la bibliothèque musicale mpv locale.") from erreur
    if (not isinstance(contenu, dict) or set(contenu) != {"version", "playlists"}
            or contenu["version"] != 1 or not isinstance(contenu["playlists"], list)):
        raise ValueError("La bibliothèque mpv locale a un format invalide.")

    playlists = []
    identifiants = set()
    noms = set()
    for playlist in contenu["playlists"]:
        if (not isinstance(playlist, dict)
                or set(playlist) != {"id", "nom", "pistes"}
                or not isinstance(playlist["id"], str)
                or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", playlist["id"])
                or not isinstance(playlist["nom"], str)
                or not 1 <= len(playlist["nom"].strip()) <= 60
                or not isinstance(playlist["pistes"], list)
                or len(playlist["pistes"]) > 1000):
            raise ValueError("Une playlist de la bibliothèque mpv est invalide.")
        playlist_id = playlist["id"]
        nom = playlist["nom"].strip()
        if playlist_id in identifiants or nom.casefold() in noms:
            raise ValueError("La bibliothèque mpv contient des playlists en double.")
        if playlist_id in {"favoris", "travail"}:
            nom_attendu = "Favoris" if playlist_id == "favoris" else "Travail"
            if nom != nom_attendu:
                raise ValueError("Le nom d'une playlist mpv intégrée a été modifié.")
        pistes = []
        ids_pistes = set()
        for piste in playlist["pistes"]:
            if (not isinstance(piste, dict) or set(piste) != {"id", "titre", "recherche"}
                    or not isinstance(piste["id"], str)
                    or not re.fullmatch(r"[a-f0-9]{32}", piste["id"])
                    or not isinstance(piste["titre"], str)
                    or not 1 <= len(piste["titre"].strip()) <= 250
                    or not isinstance(piste["recherche"], str)
                    or not 1 <= len(piste["recherche"].strip()) <= 300
                    or piste["id"] in ids_pistes):
                raise ValueError("Une référence musicale de la bibliothèque mpv est invalide.")
            ids_pistes.add(piste["id"])
            pistes.append(dict(piste))
        identifiants.add(playlist_id)
        noms.add(nom.casefold())
        playlists.append({"id": playlist_id, "nom": nom, "pistes": pistes})

    for playlist in _playlists_vides():
        if playlist["id"] not in identifiants:
            playlists.insert(0 if playlist["id"] == "favoris" else 1, playlist)
    if len(playlists) > 50:
        raise ValueError("La bibliothèque mpv contient trop de playlists.")
    return playlists


def _sauver_playlists(playlists):
    temporaire = FICHIER_PLAYLISTS.with_name(
        f"{FICHIER_PLAYLISTS.name}.{uuid.uuid4().hex}.tmp")
    try:
        FICHIER_PLAYLISTS.parent.mkdir(parents=True, exist_ok=True)
        temporaire.write_text(
            json.dumps({"version": 1, "playlists": playlists},
                       ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8")
        temporaire.replace(FICHIER_PLAYLISTS)
    except OSError as erreur:
        LOG.exception("Impossible d'enregistrer la bibliothèque de playlists mpv.")
        raise RuntimeError("Impossible d'enregistrer la bibliothèque musicale mpv locale.") from erreur
    finally:
        if temporaire.exists():
            temporaire.unlink()


def playlists_locales():
    """Retourne les playlists et leurs références de recherche, sans fichier audio."""
    with _VERROU_PLAYLISTS:
        return _charger_playlists()


def creer_playlist(nom):
    nom = " ".join(str(nom or "").split())
    if not 1 <= len(nom) <= 60 or any(ord(caractere) < 32 for caractere in nom):
        raise ValueError("Le nom de playlist doit contenir de 1 à 60 caractères.")
    with _VERROU_PLAYLISTS:
        playlists = _charger_playlists()
        if any(playlist["nom"].casefold() == nom.casefold() for playlist in playlists):
            raise ValueError("Une playlist porte déjà ce nom.")
        if len(playlists) >= 50:
            raise ValueError("La limite de 50 playlists est atteinte.")
        playlist = {"id": uuid.uuid4().hex, "nom": nom, "pistes": []}
        playlists.append(playlist)
        _sauver_playlists(playlists)
        return playlist


def supprimer_playlist(playlist_id):
    if playlist_id in {"favoris", "travail"}:
        raise ValueError("Les playlists intégrées Favoris et Travail ne peuvent pas être supprimées.")
    with _VERROU_PLAYLISTS:
        playlists = _charger_playlists()
        restante = [p for p in playlists if p["id"] != playlist_id]
        if len(restante) == len(playlists):
            raise ValueError("Playlist mpv introuvable.")
        _sauver_playlists(restante)
    if _ETAT.get("playlist_id") == playlist_id:
        _effacer_playlist_active()
    return True


def ajouter_piste(playlist_id, recherche, titre=None):
    recherche = _valider_recherche(recherche)
    titre = " ".join(str(titre or "").split())[:250] or recherche
    with _VERROU_PLAYLISTS:
        playlists = _charger_playlists()
        playlist = next((p for p in playlists if p["id"] == playlist_id), None)
        if playlist is None:
            raise ValueError("Playlist mpv introuvable.")
        if len(playlist["pistes"]) >= 1000:
            raise ValueError("Cette playlist a atteint la limite de 1 000 titres.")
        if any(p["recherche"].casefold() == recherche.casefold()
               for p in playlist["pistes"]):
            raise ValueError("Cette recherche est déjà présente dans la playlist.")
        piste = {"id": uuid.uuid4().hex, "titre": titre, "recherche": recherche}
        playlist["pistes"].append(piste)
        _sauver_playlists(playlists)
        _actualiser_file_playlist(playlist)
        return piste


def supprimer_piste(playlist_id, piste_id):
    with _VERROU_PLAYLISTS:
        playlists = _charger_playlists()
        playlist = next((p for p in playlists if p["id"] == playlist_id), None)
        if playlist is None:
            raise ValueError("Playlist mpv introuvable.")
        restantes = [p for p in playlist["pistes"] if p["id"] != piste_id]
        if len(restantes) == len(playlist["pistes"]):
            raise ValueError("Titre introuvable dans cette playlist.")
        playlist["pistes"] = restantes
        _sauver_playlists(playlists)
        _actualiser_file_playlist(playlist)


def ajouter_morceau_en_cours(playlist_id):
    if etat() is None:
        raise ValueError("Aucun morceau mpv n'est en cours à ajouter.")
    recherche = str(_ETAT.get("recherche") or "").strip()
    titre = str(_ETAT.get("titre") or "").strip()
    if not recherche:
        if not titre:
            raise ValueError("Aucun morceau mpv n'est en cours à ajouter.")
        recherche = titre
    return ajouter_piste(playlist_id, recherche, titre or recherche)


# ------------------------------------------------------------------ miniatures

# Recherche -> identifiant de video YouTube, pour afficher une miniature par titre dans
# le HUD. Seuls ces identifiants publics sont gardes, a cote des playlists.
FICHIER_MINIATURES = RACINE / "logs" / "mpv" / "miniatures.json"
_ID_VIDEO = re.compile(r"(?:[?&]v=|youtu\.be/|/shorts/|/embed/|/live/)([A-Za-z0-9_-]{11})(?![A-Za-z0-9_-])")
_VERROU_MINIATURES = threading.Lock()
_RESOLUTIONS = threading.BoundedSemaphore(2)      # au plus 2 yt-dlp a la fois


def id_video(adresse):
    """Identifiant YouTube contenu dans une adresse, ou None."""
    m = _ID_VIDEO.search(str(adresse or ""))
    return m.group(1) if m else None


def url_miniature(video_id):
    return f"https://i.ytimg.com/vi/{video_id}/mqdefault.jpg"


def _cache_miniatures():
    try:
        contenu = json.loads(FICHIER_MINIATURES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(contenu, dict):
        return {}
    return {k: v for k, v in contenu.items()
            if isinstance(k, str) and isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9_-]{11}", v)}


def _memoriser_video(recherche, adresse):
    video = id_video(adresse)
    cle = " ".join(str(recherche or "").split()).casefold()
    if not video or not cle or id_video(cle):
        return
    with _VERROU_MINIATURES:
        cache = _cache_miniatures()
        if cache.get(cle) == video:
            return
        cache[cle] = video
        if len(cache) > 5000:                     # borne : les plus anciennes partent
            cache = dict(list(cache.items())[-5000:])
        try:
            FICHIER_MINIATURES.parent.mkdir(parents=True, exist_ok=True)
            FICHIER_MINIATURES.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        except OSError:
            LOG.warning("lecteur: cache des miniatures non enregistre")


def miniature_recherche(recherche):
    """URL de miniature d'une recherche : adresse directe, cache, sinon une recherche
    yt-dlp (une fois, puis gardee). None si introuvable."""
    video = id_video(recherche)
    if video:
        return url_miniature(video)
    cle = " ".join(str(recherche or "").split()).casefold()
    video = _cache_miniatures().get(cle)
    if video:
        return url_miniature(video)
    with _RESOLUTIONS:
        video = _cache_miniatures().get(cle)          # resolue entre-temps par un voisin
        if not video:
            try:
                _titre, adresse, _duree = chercher(recherche)
            except (RuntimeError, OSError, ValueError):
                return None
            _memoriser_video(recherche, adresse)
            video = id_video(adresse)
    return url_miniature(video) if video else None


def miniature_piste(playlist_id, piste_id):
    playlist = next((p for p in playlists_locales() if p["id"] == playlist_id), None)
    piste = next((p for p in (playlist or {}).get("pistes", []) if p["id"] == piste_id), None)
    return miniature_recherche(piste["recherche"]) if piste else None


# ------------------------------------------------------------------ console

def console(message):
    """Affiche dans la console sans planter sur un titre exotique (emoji...)."""
    texte = f"  [lecteur] {message}"
    try:
        print(texte, flush=True)
    except UnicodeEncodeError:
        codage = getattr(sys.stdout, "encoding", None) or "ascii"
        print(texte.encode(codage, "replace").decode(codage, "replace"), flush=True)


# ------------------------------------------------------------------ dependances

def _trouver(reglage_exe, nom, emplacements):
    """Chemin configure, puis emplacements d'installation connus, puis PATH. Le PATH
    vient en dernier : pour mpv.net il renverrait mpvnet.com, un lanceur console,
    alors qu'on veut surveiller le vrai programme mpvnet.exe."""
    candidats = [str(reglage(reglage_exe, "") or "").strip()]
    candidats += [os.path.expandvars(p) for p in emplacements]
    candidats.append(shutil.which(nom + ".exe") or shutil.which(nom) or "")
    return next((c for c in candidats if c and "%" not in c and Path(c).is_file()), None)


def mpvnet_exe():
    return _trouver("lecteur.mpvnet", "mpvnet", _MPVNET)


def ytdlp_exe():
    return _trouver("lecteur.ytdlp", "yt-dlp", _YTDLP)


def dependances_manquantes():
    """Liste lisible de ce qui manque (vide si tout est la)."""
    manque = []
    if not mpvnet_exe():
        manque.append("mpv.net (mpvnet.exe) introuvable : installe-le ou renseigne lecteur.mpvnet")
    if not ytdlp_exe():
        manque.append("yt-dlp introuvable : « winget install yt-dlp » ou renseigne lecteur.ytdlp")
    return manque


def verifier_au_demarrage():
    """Appele par jarvis.py au lancement : annonce ce qui est trouve ou manque."""
    mpv, ytdlp = mpvnet_exe(), ytdlp_exe()
    console(f"mpv.net : {mpv}" if mpv else "mpv.net : MANQUANT (la musique ne pourra pas jouer)")
    console(f"yt-dlp  : {ytdlp}" if ytdlp else "yt-dlp  : MANQUANT (pas de recherche YouTube)")
    for m in dependances_manquantes():
        LOG.warning("lecteur: %s", m)
    return not dependances_manquantes()


# ------------------------------------------------------------------ canal de commande (IPC)

def ipc(commande, delai=2.0):
    """Envoie une commande JSON a mpv et renvoie sa reponse (dict), ou None si aucun
    lecteur n'ecoute. Ne bloque jamais plus de `delai` secondes."""
    resultat = {}

    def echanger():
        try:
            with open(PIPE, "r+b", buffering=0) as canal:
                canal.write((json.dumps({"command": commande, "request_id": 1}) + "\n").encode("utf-8"))
                while True:
                    ligne = canal.readline()
                    if not ligne:
                        return
                    reponse = json.loads(ligne.decode("utf-8", "replace"))
                    if reponse.get("request_id") == 1:   # on ignore les evenements
                        resultat["r"] = reponse
                        return
        except (OSError, ValueError):
            return

    fil = threading.Thread(target=echanger, daemon=True)
    fil.start()
    fil.join(delai)
    return resultat.get("r")


def propriete(nom):
    r = ipc(["get_property", nom])
    return r.get("data") if r and r.get("error") == "success" else None


def actif():
    """Vrai si le lecteur de Jarvis tourne (meme en pause)."""
    return ipc(["get_property", "idle-active"]) is not None


def etat():
    """{titre, pause, position} du lecteur de Jarvis, ou None s'il ne tourne pas."""
    if not actif():
        return None
    if propriete("idle-active"):
        return None
    return {"titre": propriete("media-title") or _ETAT["titre"],
            "pause": bool(propriete("pause")),
            "position": propriete("playback-time")}


def etat_hud():
    """État public mpv pour le HUD, sans chemin ni URL de média."""
    lecture = etat()
    if lecture is None:
        return {"ok": True, "lecture": None, "playlists": playlists_locales()}
    playlist_id = _ETAT.get("playlist_id")
    playlist_nom = _ETAT.get("playlist_nom", "")
    return {
        "ok": True,
        "lecture": {
            "titre": lecture["titre"],
            "pause": lecture["pause"],
            "playlist_id": playlist_id,
            "playlist_nom": playlist_nom,
            "piste_id": _ETAT.get("piste_id"),
            "miniature": url_miniature(id_video(_ETAT.get("url"))) if id_video(_ETAT.get("url")) else "",
        },
        "playlists": playlists_locales(),
    }


def _effacer_playlist_active():
    _ETAT.update(
        playlist_id=None, playlist_nom="", playlist_pistes=[],
        playlist_index=-1, piste_id=None)


def _actualiser_file_playlist(playlist):
    if _ETAT.get("playlist_id") != playlist["id"]:
        return
    piste_id = _ETAT.get("piste_id")
    pistes = [dict(piste) for piste in playlist["pistes"]]
    index = next((i for i, piste in enumerate(pistes) if piste["id"] == piste_id), -1)
    _ETAT.update(
        playlist_nom=playlist["nom"], playlist_pistes=pistes,
        playlist_index=index, piste_id=piste_id if index >= 0 else None)


# ------------------------------------------------------------------ recherche

def chercher(recherche):
    """Premier resultat YouTube : (titre, adresse, duree). Leve RuntimeError avec
    l'erreur reelle de yt-dlp en cas d'echec."""
    ytdlp = ytdlp_exe()
    cible = recherche if recherche.startswith(("http://", "https://")) else f"ytsearch1:{recherche}"
    try:
        r = subprocess.run(
            [ytdlp, "--no-playlist", "--no-warnings", "--skip-download",
             "--print", "title", "--print", "duration_string", "--print", "webpage_url", cible],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=40,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        raise RuntimeError("yt-dlp n'a pas repondu en 40 s (connexion internet ?)") from None
    lignes = [l.strip() for l in (r.stdout or "").splitlines() if l.strip()]
    if r.returncode != 0 or len(lignes) < 3:
        erreur = (r.stderr or "").strip().splitlines()
        raise RuntimeError(erreur[-1] if erreur else f"aucun resultat pour « {recherche} »")
    titre, duree, adresse = lignes[-3], lignes[-2], lignes[-1]
    return titre, adresse, ("" if duree in ("NA", "None") else duree)


# ------------------------------------------------------------------ lecture

def commande_lancement(adresse, video=False):
    """Ligne de commande de mpv.net. Musique : audio seul, fenetre reduite. Video :
    image et fenetre visible. Toujours : volume impose (mpv.net memorise sinon le
    dernier volume, parfois quasi nul), canal de commande, journal d'erreurs."""
    volume = max(0, min(int(reglage("lecteur.volume", 70) or 70), 130))
    commande = [
        mpvnet_exe(),
        f"--input-ipc-server={PIPE}",
        "--process-instance=multi",          # notre propre lecteur, jamais une autre fenetre
        "--idle=yes",
        f"--volume={volume}",
        f"--script-opts=ytdl_hook-ytdl_path={ytdlp_exe()}",
        f"--log-file={JOURNAL_MPV}",
    ]
    if video:
        commande.append("--ytdl-format=bestvideo[height<=1080]+bestaudio/best")
    else:
        commande += ["--video=no", "--force-window=no", "--ytdl-format=bestaudio/best"]
        if str(reglage("lecteur.fenetre", "reduite") or "reduite").lower() != "visible":
            commande.append("--window-minimized=yes")
    return commande + [adresse]


def _erreur_journal():
    """Derniere erreur ecrite par mpv dans logs/mpv.log (lignes [e])."""
    try:
        lignes = JOURNAL_MPV.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    erreurs = [l.split("]", 3)[-1].strip() for l in lignes if "][e][" in l]
    return erreurs[-1] if erreurs else ""


def _attendre_lecture(adresse, processus):
    """Attend que la lecture demarre vraiment. Renvoie (ok, detail)."""
    limite = time.monotonic() + max(5, int(reglage("lecteur.delai_confirmation", 25) or 25))
    while time.monotonic() < limite:
        time.sleep(0.5)
        if processus is not None and processus.poll() is not None:
            erreur = _erreur_journal()
            return False, f"mpv.net s'est ferme (code {processus.returncode})" + (
                f" : {erreur}" if erreur else "")
        position = propriete("playback-time")
        chemin = propriete("path")
        if position is not None and position > 0 and chemin == adresse:
            return True, ""
        if chemin is None and propriete("idle-active") is True and processus is None:
            erreur = _erreur_journal()
            if erreur:
                return False, erreur
    return False, _erreur_journal() or "la lecture n'a pas demarre a temps"


def jouer(adresse, titre, video=False, recherche=None):
    """Lance (ou remplace) la lecture et confirme qu'elle tourne. Renvoie (ok, detail)."""
    with _VERROU:
        JOURNAL_MPV.parent.mkdir(parents=True, exist_ok=True)
        if actif() and bool(_ETAT.get("video")) != bool(video):
            ipc(["quit"])                    # audio seul <-> video : nouveau lecteur
            for _ in range(20):
                if not actif():
                    break
                time.sleep(0.15)
        if actif():
            ipc(["loadfile", adresse, "replace"])
            ipc(["set_property", "pause", False])
            processus = None
        else:
            try:
                processus = subprocess.Popen(
                    commande_lancement(adresse, video), stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, close_fds=True)
            except OSError as e:
                return False, f"impossible de demarrer mpv.net ({e})"
            _ETAT.update(processus=processus, video=bool(video))
        ok, detail = _attendre_lecture(adresse, processus)
        if ok:
            _ETAT.update(titre=titre, url=adresse, recherche=recherche or titre)
            _memoriser_video(recherche or titre, adresse)
            _surveiller()
        return ok, detail


def _executer_recherche(recherche, video=False, dans_playlist=False):
    if not dans_playlist and str(recherche or "").strip():
        _effacer_playlist_active()
    manque = dependances_manquantes()
    if manque:
        for erreur in manque:
            console("ERREUR : " + erreur)
        return "Je ne peux pas jouer de musique : " + " ; ".join(manque) + ".", False

    recherche = " ".join(str(recherche or "").split())
    if not recherche:
        e = etat()
        if e and e["pause"]:
            ipc(["set_property", "pause", False])
            console(f"reprise : {e['titre']}")
            return f"Je reprends « {e['titre']} ».", True
        if e:
            return f"« {e['titre']} » est deja en cours de lecture.", True
        recherche = str(reglage("lecteur.recherche_defaut", "lofi hip hop")
                        or "lofi hip hop")

    console(f"recherche YouTube : {recherche}")
    try:
        titre, adresse, duree = chercher(recherche)
    except RuntimeError as erreur:
        console(f"ECHEC de la recherche : {erreur}")
        LOG.warning("lecteur: recherche « %s » en echec : %s", recherche, erreur)
        return f"Je n'ai pas trouve de musique pour « {recherche} » ({erreur}).", False

    console(f"trouve : {titre}" + (f" ({duree})" if duree else "") + f" -> {adresse}")
    ok, detail = jouer(adresse, titre, video=bool(video), recherche=recherche)
    if not ok:
        console(f"ECHEC du lecteur : {detail}")
        LOG.warning("lecteur: lecture de %s en echec : %s", adresse, detail)
        return f"Je n'arrive pas a lancer « {titre} » : {detail}.", False
    console(("VIDEO" if video else "LECTURE") + f" EN COURS (verifiee) : {titre}")
    LOG.info("lecteur: lecture de « %s » (%s)", titre, adresse)
    return f"C'est parti : « {titre} »" + (" (video)." if video else "."), True


def _lire_piste_playlist(playlist_id, index, pistes=None, nom=None):
    if pistes is None:
        playlist = next((p for p in playlists_locales() if p["id"] == playlist_id), None)
        if playlist is None:
            raise ValueError("Playlist mpv introuvable.")
        pistes, nom = playlist["pistes"], playlist["nom"]
    if not pistes:
        raise ValueError("Cette playlist ne contient encore aucun titre.")
    if index < 0 or index >= len(pistes):
        raise ValueError("Ce titre n'existe plus dans la playlist.")
    piste = pistes[index]
    _ETAT.update(
        playlist_id=playlist_id, playlist_nom=nom or "",
        playlist_pistes=[dict(element) for element in pistes],
        playlist_index=index, piste_id=piste["id"])
    message, ok = _executer_recherche(piste["recherche"], dans_playlist=True)
    if not ok:
        _effacer_playlist_active()
        raise RuntimeError(message)
    return message


def lire_playlist(playlist_id):
    playlist = next((p for p in playlists_locales() if p["id"] == playlist_id), None)
    if playlist is None:
        raise ValueError("Playlist mpv introuvable.")
    return _lire_piste_playlist(playlist_id, 0, playlist["pistes"], playlist["nom"])


def lire_piste_playlist(playlist_id, piste_id):
    playlist = next((p for p in playlists_locales() if p["id"] == playlist_id), None)
    if playlist is None:
        raise ValueError("Playlist mpv introuvable.")
    index = next((i for i, piste in enumerate(playlist["pistes"])
                  if piste["id"] == piste_id), None)
    if index is None:
        raise ValueError("Titre introuvable dans cette playlist.")
    return _lire_piste_playlist(
        playlist_id, index, playlist["pistes"], playlist["nom"])


def _lire_piste_playlist_suivante():
    playlist_id = _ETAT.get("playlist_id")
    pistes = _ETAT.get("playlist_pistes") or []
    index = int(_ETAT.get("playlist_index", -1)) + 1
    if not playlist_id or index >= len(pistes):
        _effacer_playlist_active()
        return False
    piste = pistes[index]
    _ETAT.update(playlist_index=index, piste_id=piste["id"])
    message, ok = _executer_recherche(piste["recherche"], dans_playlist=True)
    if not ok:
        _effacer_playlist_active()
        LOG.warning("La lecture de la playlist mpv s'arrête : %s", message)
        return False
    return True


# ------------------------------------------------------------------ indicateur (HUD)

def _hud(titre, pause=False):
    try:
        import hud
        if hud._SERVEUR is not None:
            hud.lecture(titre, pause)
    except Exception:
        pass


def _surveiller():
    """Tache de fond : tient le HUD a jour (titre, pause) et detecte la fin."""
    fil = _ETAT["surveillance"]
    if fil is not None and fil.is_alive():
        return

    def boucle():
        dernier = None
        while True:
            e = etat()
            if e is None:
                if actif() and _ETAT.get("playlist_id"):
                    if _lire_piste_playlist_suivante():
                        continue
                _hud(None)
                console("lecteur ferme.")
                return
            courant = (e["titre"], e["pause"])
            if courant != dernier:
                _hud(e["titre"], e["pause"])
                dernier = courant
            time.sleep(2)

    _ETAT["surveillance"] = threading.Thread(target=boucle, name="lecteur-hud", daemon=True)
    _ETAT["surveillance"].start()


# ------------------------------------------------------------------ commandes de transport

def _est_musique():
    """Faux pour une video ou un fichier local (« lecture ») ; vrai sinon (musique)."""
    adresse = str(_ETAT.get("url") or "")
    return not _ETAT.get("video") and (not adresse or adresse.startswith("http"))


def _trouver_playlist_contexte(playlist_id=None):
    """Retrouve la playlist et l'index de la piste actuelle ou cible."""
    try:
        playlists = playlists_locales()
    except Exception:
        return None, -1
    if not playlists:
        return None, -1

    # 1. Si playlist_id explicite est donne (ex: selectionne dans le HUD)
    if playlist_id:
        cible = next((p for p in playlists if p["id"] == playlist_id), None)
        if cible and cible.get("pistes"):
            titre_actuel = sans_accents(str(propriete("media-title") or _ETAT.get("titre") or "").lower())
            piste_id = _ETAT.get("piste_id")
            for i, p in enumerate(cible["pistes"]):
                if piste_id and p.get("id") == piste_id:
                    return cible, i
                t_piste = sans_accents(str(p.get("titre") or "").lower())
                if t_piste and (t_piste == titre_actuel or t_piste in titre_actuel or titre_actuel in t_piste):
                    return cible, i
            return cible, 0

    # 2. Chercher dans toutes les playlists locales si le morceau en cours y figure
    titre_actuel = sans_accents(str(propriete("media-title") or _ETAT.get("titre") or "").lower())
    rech_actuelle = sans_accents(str(_ETAT.get("recherche") or "").lower())
    piste_id = _ETAT.get("piste_id")

    for pl in playlists:
        for i, p in enumerate(pl.get("pistes") or []):
            if piste_id and p.get("id") == piste_id:
                return pl, i
            t_piste = sans_accents(str(p.get("titre") or "").lower())
            if t_piste and (t_piste == titre_actuel or t_piste in titre_actuel or titre_actuel in t_piste):
                return pl, i
            r_piste = sans_accents(str(p.get("recherche") or "").lower())
            if r_piste and rech_actuelle and (r_piste == rech_actuelle or r_piste in rech_actuelle):
                return pl, i

    # 3. Repli : si une playlist avec pistes existe
    for pl in playlists:
        if pl.get("pistes"):
            return pl, 0

    return None, -1


def commande_transport(action, playlist_id=None):
    """Pause, stop, suivant... appliques au lecteur de Jarvis s'il tourne.
    Renvoie la phrase de resultat, ou None si le lecteur ne tourne pas."""
    if not actif():
        return None
    titre = propriete("media-title") or _ETAT["titre"] or "la musique"
    if action == "pause":
        ipc(["cycle", "pause"])
        en_pause = bool(propriete("pause"))
        console(("pause : " if en_pause else "reprise : ") + titre)
        quoi = "Musique" if _est_musique() else "Lecture"
        return f"{quoi} en pause." if en_pause else f"Je reprends « {titre} »."
    if action == "reprendre":
        ipc(["set_property", "pause", False])
        return f"Je reprends « {titre} »."
    if action == "stop":
        _effacer_playlist_active()
        ipc(["quit"])
        console("arret du lecteur")
        return "J'arrete la musique." if _est_musique() else "J'arrete la lecture."
    if action in ("monter", "baisser"):
        pas = int(reglage("lecteur.pas_volume", 10) or 10)
        ipc(["add", "volume", pas if action == "monter" else -pas])
        volume = propriete("volume")
        if volume is None:
            return "Je n'ai pas pu lire le volume du lecteur."
        console(f"volume du lecteur : {volume:.0f} %")
        return f"Volume du lecteur a {volume:.0f} pour cent."
    if action == "muet":
        ipc(["cycle", "mute"])
        return "Son de la musique coupe." if propriete("mute") else "Son de la musique remis."
    if action in ("suivant", "precedent"):
        # 1. Playlist locale : active ou retrouvee via contexte
        pl_id = _ETAT.get("playlist_id") or playlist_id
        pistes = _ETAT.get("playlist_pistes")
        index = _ETAT.get("playlist_index")
        nom = _ETAT.get("playlist_nom")

        if not (pl_id and pistes):
            pl_trouvee, idx_trouve = _trouver_playlist_contexte(pl_id)
            if pl_trouvee and pl_trouvee.get("pistes"):
                pl_id = pl_trouvee["id"]
                pistes = pl_trouvee["pistes"]
                nom = pl_trouvee.get("nom", "")
                index = idx_trouve if idx_trouve >= 0 else 0

        if pl_id and pistes:
            index = int(index if index is not None and index >= 0 else 0)
            if action == "suivant":
                index = (index + 1) % len(pistes)
            else:
                index = (index - 1) % len(pistes)
            return _lire_piste_playlist(pl_id, index, pistes, nom)

        # 2. Playlist interne mpv (ex: URL de playlist YouTube ou liste multi-fichiers)
        try:
            nb_pistes_mpv = propriete("playlist-count")
            if nb_pistes_mpv and int(nb_pistes_mpv) > 1:
                cmd = "playlist-next" if action == "suivant" else "playlist-prev"
                ipc([cmd, "weak"])
                return "Piste suivante." if action == "suivant" else "Piste précédente."
        except Exception:
            pass

        # 3. Chapitres internes de la vidéo (ex: compilation de plusieurs morceaux)
        try:
            nb_chapitres = propriete("chapters")
            if nb_chapitres and int(nb_chapitres) > 1:
                chap_actuel = int(propriete("chapter") or 0)
                cmd_add = 1 if action == "suivant" else -1
                ipc(["add", "chapter", cmd_add])
                nom_chap = propriete("chapter-metadata/by-key/title") or ""
                cible_num = (chap_actuel + 2) if action == "suivant" else max(1, chap_actuel)
                detail = f" : {nom_chap}" if nom_chap else f" ({cible_num}/{nb_chapitres})"
                return f"Piste suivante{detail}." if action == "suivant" else f"Piste précédente{detail}."
        except Exception:
            pass

        return ("Il n'y a qu'un morceau en cours. Demande-moi un autre titre "
                "(« joue … ») pour changer de musique.")
    return None


# ------------------------------------------------------------------ outils vocaux

@outil(
    nom="lire_musique",
    description="SEUL outil capable de LANCER un son : cherche sur YouTube et joue dans le "
                "lecteur mpv.net. A utiliser pour TOUTE demande d'ecouter ou de regarder "
                "quelque chose (sans Spotify explicite) : 'mets de la musique', 'joue Get "
                "Lucky de Daft Punk', 'lance l'opening 1 de City Hunter', 'mets du jazz', "
                "'mets la video de ...'. recherche = titre, artiste, style ; vide = reprendre "
                "la musique en pause ou jouer la selection par defaut. video=true pour voir "
                "l'image. Pour pause / reprendre / stop sur ce qui joue, utilise controler_media.",
    parametres={
        "type": "object",
        "properties": {
            "recherche": {"type": "string",
                          "description": "Titre, artiste, style ou adresse YouTube. Vide = par defaut."},
            "video": {"type": "boolean",
                      "description": "true pour afficher la video (clip, film...), false = audio seul."},
        },
    },
    lent=True,
    phrase_attente="Je cherche la musique.",
    affichage="toujours",
)
def lire_musique(recherche: str = "", video: bool = False) -> str:
    message, _ = _executer_recherche(recherche, video=bool(video))
    return message


def _playlist_par_nom(nom):
    """Playlist locale dont le nom correspond (sans accents ni casse), ou None."""
    cle = " ".join(re.sub(r"[^a-z0-9]+", " ", sans_accents(str(nom or "").lower())).split())
    if not cle:
        return None
    normal = lambda t: " ".join(re.sub(r"[^a-z0-9]+", " ", sans_accents(t.lower())).split())
    playlists = playlists_locales()
    return (next((p for p in playlists if normal(p["nom"]) == cle), None)
            or next((p for p in playlists if cle in normal(p["nom"]) or normal(p["nom"]) in cle), None))


@outil(
    nom="lire_playlist_locale",
    description="Joue une playlist LOCALE de Jarvis (lecteur mpv, fenetre Musique : Favoris, "
                "Travail, et celles que l'utilisateur a creees). Pour 'lis ma playlist "
                "Favoris', 'joue la playlist Travail'. Sans nom : liste les playlists.",
    parametres={
        "type": "object",
        "properties": {"nom": {"type": "string", "description": "Nom de la playlist."}},
    },
    lent=True,
    phrase_attente="Je lance la playlist.",
)
def lire_playlist_locale(nom: str = "") -> str:
    playlist = _playlist_par_nom(nom)
    if playlist is None:
        noms = ", ".join(p["nom"] for p in playlists_locales()) or "aucune"
        return f"Je ne trouve pas la playlist « {nom} ». Tes playlists locales : {noms}."
    try:
        return lire_playlist(playlist["id"])
    except (ValueError, RuntimeError) as erreur:
        return str(erreur)


def router_playlist_locale(phrase, piece=""):
    """« lis / joue / lance (ma) playlist X » quand X est une playlist locale, ou quand
    Spotify n'est pas configure : jamais Spotify par erreur."""
    if piece:
        return None
    texte = " ".join(re.sub(r"[^a-z0-9]+", " ", sans_accents(str(phrase or "").lower())).split())
    m = re.search(r"\b(?:lis|lire|joue|jouer|lance|lancer|mets|mettre|ecoute|ecouter|demarre)\b"
                  r"(?: moi)?(?: (?:ma|la|une|mes))? playlists? (.+)$", texte)
    if not m or "spotify" in texte:
        return None
    nom = re.sub(r"^(?:locale |de |d |du )", "", m.group(1)).strip()
    if _playlist_par_nom(nom):
        return "lire_playlist_locale", {"nom": nom}
    try:
        from tools import spotify
        if spotify._configure():
            return None                      # Spotify connait peut-etre cette playlist
    except Exception:
        pass
    return "lire_playlist_locale", {"nom": nom}


@outil(
    nom="arreter_musique",
    description="Arrete completement la musique et ferme le lecteur mpv.net. Pour 'coupe la "
                "musique', 'ferme le lecteur', 'arrete la musique pour de bon'. Pour une simple "
                "pause, utilise controler_media.",
)
def arreter_musique() -> str:
    return commande_transport("stop") or "Aucune musique n'est en cours."


@outil(
    nom="musique_en_cours",
    description="Dit quelle musique joue en ce moment dans le lecteur. Pour 'c'est quoi qui "
                "joue', 'quel est ce morceau' (si c'est Jarvis qui le joue), 'tu joues quoi'.",
)
def musique_en_cours() -> str:
    e = etat()
    if e is None:
        return "Aucune musique n'est en cours dans mon lecteur."
    return f"« {e['titre']} »" + (" (en pause)." if e["pause"] else " est en cours de lecture.")
