"""
Interface visuelle de l'assistant vocal : console d'etat facon instrumentation.

Sert une petite page web en local et lui pousse l'etat en temps reel
via Server-Sent Events. Bibliotheque standard uniquement : aucun paquet
a installer. Le serveur tourne dans un thread daemon, donc importer ce
module et appeler demarrer() n'empeche jamais le programme de quitter.

Exemple :

    import hud
    hud.demarrer()
    hud.config("qwen3.5:4b", "whisper medium")
    hud.etat("ecoute")
    hud.niveau(0.6)
    hud.dire_vous("allume la lumiere de la chambre")
    hud.outil("allumer_lumiere", "chambre -> on")
    hud.dire_jarvis("C'est fait, la chambre est allumee.")

Lance directement (python hud.py) il joue un scenario en boucle pour
voir le rendu sans le reste de l'assistant.
"""

import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import webbrowser
from collections import deque
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# ---------------------------------------------------------------- reglages

PORT = 8770
_FICHIER_HTML = Path(__file__).parent / "hud.html"            # HUD classique
# HUD « Stark » (reacteur, fenetres holographiques, clavier virtuel) : web/hud_stark.html.
# Choix par config hud.interface (stark | classique) ; /classique reste toujours servi.
_PAGE_STARK = Path(__file__).parent / "web" / "hud_stark.html"
# Polices embarquees (OFL, voir web/polices/LICENCE-OFL.txt) : liste fermee, le
# HUD ne sert aucun autre fichier. Meme chemin relatif que depuis hud.html, pour
# que la page fonctionne aussi ouverte directement (file://).
_POLICES = {f"/web/polices/{nom}": Path(__file__).parent / "web" / "polices" / nom
            for nom in ("Geist.woff2", "GeistMono.woff2", "Orbitron.woff2", "Rajdhani-500.woff2",
                        "Rajdhani-600.woff2", "Rajdhani-700.woff2", "ShareTechMono-400.woff2")}
# Apercu 3D de la CAO (tools/cad.py) : page + Three.js embarque (MIT), liste fermee.
_PAGE_CAD = Path(__file__).parent / "web" / "hud_cad.html"
# Vue image (tools/images.py) : page + images de output/images designees par leur SEUL nom.
_PAGE_IMAGE = Path(__file__).parent / "web" / "hud_image.html"
# Vue « Schema » (tools/schema_electronique.py) : schemas SVG d'output/schemas, par leur SEUL nom.
_PAGE_SCHEMA = Path(__file__).parent / "web" / "hud_schema.html"
# Vue « Quotidien » (tools/quotidien.py) : reponse + liens des sources web.
_PAGE_QUOTIDIEN = Path(__file__).parent / "web" / "hud_quotidien.html"
_DOSSIER_COURS = Path(__file__).parent / "donnees" / "cours_hud"
_THREE = {f"/web/vendor/three/{nom}": Path(__file__).parent / "web" / "vendor" / "three" / nom
          for nom in ("three.module.min.js", "OrbitControls.js", "STLLoader.js")}
# <title> de hud.html : sert a retrouver la fenetre du HUD parmi les autres.
TITRE_FENETRE = "JARVIS · Console"
# Une fenetre fermee n'est rouverte qu'une fois par minute au plus.
_DELAI_REOUVERTURE = 60.0
_MODE_FENETRE = "navigateur"
_DERNIERE_OUVERTURE = 0.0
# Ecran ou ouvrir la fenetre (meme numerotation que l'overlay) ; None = laisser faire.
_ECRAN = None

# Etats possibles, envoyes tels quels a la page.
VEILLE = "veille"
ECOUTE = "ecoute"
REFLEXION = "reflexion"
PAROLE = "parole"

# ---------------------------------------------------------------- etat partage

# Instantane courant, renvoye a chaque nouveau client pour qu'il affiche
# tout de suite le bon etat sans attendre le prochain evenement.
_ETAT = {
    "etat": VEILLE,
    "niveau": 0.0,
    "modele": "",
    "stt": "",
    "routage": "",
    "budget": None,
    "hermes": None,
    "micro": False,
    "focus": False,
}

# Une file par onglet connecte. Le verrou protege l'ensemble.
_CLIENTS = set()
_CLIENTS_STARK = set()      # sous-ensemble : pages HUD Stark (savent ouvrir une fenetre)
_VERROU = threading.Lock()

# Dernieres lignes de transcription, rejouees a la reconnexion d'un client.
_HISTORIQUE = deque(maxlen=40)

_SERVEUR = None
_COMMANDES = queue.Queue(maxsize=20)
LIMITE_DOCUMENT_OCTETS = 100 * 1024 * 1024


@dataclass(frozen=True)
class CommandeHUD:
    """Sépare la question visible dans le HUD du contexte transmis au modèle."""

    message: str
    affichage: str


def recevoir_commande():
    """Renvoie une commande du HUD en attente, ou None."""
    try:
        return _COMMANDES.get_nowait()
    except queue.Empty:
        return None


def _ajouter_commande(texte, affichage=None):
    """Place une demande clavier dans la boucle principale de Jarvis."""
    if not isinstance(texte, str) or not texte.strip() or len(texte) > 32000:
        raise ValueError("Le message est vide ou dépasse la limite de 32 000 caractères.")
    if affichage is not None and (
            not isinstance(affichage, str) or not affichage.strip()
            or len(affichage) > 32000):
        raise ValueError("Le texte affiché est vide ou dépasse la limite de 32 000 caractères.")
    commande = (CommandeHUD(texte.strip(), affichage.strip())
                if affichage is not None else texte.strip())
    try:
        _COMMANDES.put_nowait(commande)
    except queue.Full:
        raise RuntimeError("Jarvis a trop de demandes en attente. Réessaie dans un instant.") from None


def _diffuser(evenement):
    """Envoie un evenement (dict) a tous les clients connectes."""
    donnees = json.dumps(evenement, ensure_ascii=False)
    with _VERROU:
        morts = []
        for fil in _CLIENTS:
            try:
                fil.put_nowait(donnees)
            except queue.Full:
                # Client qui ne lit plus : on l'abandonne.
                morts.append(fil)
        for fil in morts:
            _CLIENTS.discard(fil)


# ---------------------------------------------------------------- API publique


def etat(nom):
    """Change l'etat visuel : veille, ecoute, reflexion ou parole."""
    _ETAT["etat"] = nom
    _diffuser({"t": "etat", "v": nom})


def niveau(valeur):
    """Regle le niveau du micro, entre 0 et 1. Alimente l'oscilloscope et le vumetre."""
    v = max(0.0, min(float(valeur), 1.0))
    _ETAT["niveau"] = v
    _diffuser({"t": "niveau", "v": v})


def dire_vous(texte):
    """Ajoute une ligne de transcription cote utilisateur."""
    evenement = {"t": "vous", "texte": str(texte)}
    _HISTORIQUE.append(evenement)
    _diffuser(evenement)


def dire_jarvis(texte):
    """Ajoute une ligne de transcription cote assistant."""
    evenement = {"t": "jarvis", "texte": str(texte)}
    _HISTORIQUE.append(evenement)
    _diffuser(evenement)


def outil(nom, detail=""):
    """Signale un appel d'outil dans la transcription."""
    evenement = {"t": "outil", "nom": str(nom), "detail": str(detail)}
    _HISTORIQUE.append(evenement)
    _diffuser(evenement)


def config(modele, stt):
    """Renseigne le releve d'etat : modele de langage et moteur d'ecoute."""
    _ETAT["modele"] = modele
    _ETAT["stt"] = stt
    _diffuser({"t": "config", "modele": modele, "stt": stt})


def lecture(titre, pause=False):
    """Musique du lecteur mpv.net (tools/lecteur.py) : titre, ou None quand il s'arrete."""
    _ETAT["lecture"] = {"titre": titre, "pause": bool(pause)} if titre else None
    _diffuser({"t": "lecture", "titre": titre or "", "pause": bool(pause)})


def reveil(phrase):
    """Phrase du mot d'activation affichee par la page (ex. « Hey Jarvis »)."""
    _ETAT["phrase_reveil"] = str(phrase)
    _diffuser({"t": "reveil", "phrase": str(phrase)})


def routage(mode):
    """Mode de routage courant (local / hybride / qualite)."""
    _ETAT["routage"] = mode
    _diffuser({"t": "routage", "v": mode})


def budget(cout_jour, plafond=None, pct=0.0):
    """Budget consomme du jour (cout $, plafond $, fraction 0..1)."""
    _ETAT["budget"] = {"cout": cout_jour, "plafond": plafond, "pct": pct}
    _diffuser({"t": "budget", "cout": cout_jour, "plafond": plafond, "pct": pct})


def hermes(taches, tokens=None):
    """Activite Hermes : nb de taches en cours + tokens consommes (part Hermes)."""
    _ETAT["hermes"] = {"taches": taches, "tokens": tokens}
    _diffuser({"t": "hermes", "taches": taches, "tokens": tokens})


def confirmation(actif):
    """Indicateur d'attente d'une confirmation vocale (bandeau)."""
    _diffuser({"t": "confirmation", "v": bool(actif)})


def confirmation_cloud(actif, raison=""):
    """Indicateur d'attente d'une confirmation de basculement cloud (bandeau)."""
    texte = "Basculement Cloud demandé. Accepter ?"
    if raison:
        texte = f"Basculement Cloud demandé ({raison}). Accepter ?"
    _diffuser({"t": "confirmation_cloud", "v": bool(actif), "texte": texte})


def micro(muet):
    """Micro coupe (wake word en pause) ou non."""
    _ETAT["micro"] = bool(muet)
    _diffuser({"t": "micro", "v": bool(muet)})


def focus(actif):
    """Active ou désactive l'accent rouge du mode concentration."""
    _ETAT["focus"] = bool(actif)
    _diffuser({"t": "focus", "v": bool(actif)})


# Vues que le HUD Stark sait ouvrir dans une fenetre holographique.
VUES_HUD = frozenset({"cao", "images", "schema", "quotidien", "musique", "classique"})


def _page_interface():
    """Page servie a la racine : HUD Stark par defaut, classique sur demande."""
    try:
        from core.config import reglage
        choix = str(reglage("hud.interface", "stark") or "stark").strip().lower()
    except Exception:
        choix = "stark"
    return _FICHIER_HTML if choix == "classique" or not _PAGE_STARK.is_file() else _PAGE_STARK


def mains(liste):
    """Bouts de doigts suivis par la webcam (mode doigts), vers les seuls HUD Stark.
    Jamais gardes dans l'historique : ~24 envois par seconde."""
    donnees = json.dumps({"t": "mains", "v": liste}, ensure_ascii=False)
    with _VERROU:
        for fil in list(_CLIENTS_STARK):
            try:
                fil.put_nowait(donnees)
            except queue.Full:
                pass          # client en retard : cette image de doigts est simplement perdue


def afficher_dans_hud(vue):
    """Ouvre `vue` (cao, images, schema, quotidien...) dans une fenetre du HUD Stark.

    Renvoie False si aucun HUD Stark n'est affiche : l'appelant ouvre alors sa
    propre fenetre, comme avant."""
    if vue not in VUES_HUD:
        return False
    with _VERROU:
        present = bool(_CLIENTS_STARK)
    if present:
        _diffuser({"t": "fenetre", "v": vue})
    return present


def demo(actif):
    """Affiche un badge DEMO (scenario de demonstration, rien de reel)."""
    _diffuser({"t": "demo", "v": bool(actif)})


# ------------------------------------------------------ controles rapides HUD


def _libelle_modele_actif():
    """Libelle public du LLM actif, sans lire ni exposer aucune cle API."""
    from core.config import reglage
    from core.routage import mode_actuel

    mode = mode_actuel()
    if mode == "local":
        if reglage("ollama.cerveau_cloud", False):
            return f"Ollama · {reglage('ollama.modele_cloud', '')}"
        return f"Ollama · {reglage('ollama.modele', 'qwen2.5:7b')}"

    from core import cloud
    fournisseur = cloud.fournisseur()
    marque = "OpenAI" if fournisseur == "openai" else "Claude"
    return f"{marque} · {cloud.modele(qualite=(mode == 'qualite'))}"


def _synchroniser_controles():
    """Actualise le releve du HUD apres une bascule faite dans son tiroir."""
    from core.routage import mode_actuel

    config(_libelle_modele_actif(), _ETAT.get("stt", ""))
    routage(mode_actuel())


def _etat_controles():
    """Etat strictement non sensible utilise par le tiroir de configuration."""
    from core import cloud, panneau
    from core.config import reglage
    from core.routage import mode_actuel

    mode = mode_actuel()
    fournisseur = cloud.fournisseur()
    openai = panneau._openai_etat()
    eleven = panneau._elevenlabs_voix()
    installes = panneau._ollama_installes()

    modeles_openai = list(openai.get("catalogue", []))
    noms_openai = {m.get("nom") for m in modeles_openai}
    for nom in (reglage("openai.modele", cloud.modele_par_defaut("openai")),
                reglage("openai.modele_qualite",
                        cloud.modele_par_defaut("openai", qualite=True))):
        if nom and nom not in noms_openai:
            modeles_openai.append({"nom": nom, "role": "Configure manuellement",
                                    "accessible": None})
            noms_openai.add(nom)

    modeles_anthropic = []
    for nom in (reglage("anthropic.modele", cloud.modele_par_defaut("anthropic")),
                reglage("anthropic.modele_qualite",
                        cloud.modele_par_defaut("anthropic", qualite=True))):
        if nom and nom not in modeles_anthropic:
            modeles_anthropic.append(nom)

    locaux = [m.get("nom", "") for m in installes if m.get("nom")]
    local_actif = str(reglage("ollama.modele", "qwen2.5:7b"))
    if local_actif and local_actif not in locaux:
        locaux.insert(0, local_actif)

    return {
        "ok": True,
        "mode": mode,
        "modele_actif": _libelle_modele_actif(),
        "cloud": {
            "fournisseur": fournisseur,
            "configure": {
                "openai": bool(openai.get("configure")),
                "anthropic": bool(reglage("anthropic.cle", "")),
            },
            "courants": {
                "openai": {
                    "hybride": reglage(
                        "openai.modele", cloud.modele_par_defaut("openai")),
                    "qualite": reglage(
                        "openai.modele_qualite",
                        cloud.modele_par_defaut("openai", qualite=True)),
                },
                "anthropic": {
                    "hybride": reglage(
                        "anthropic.modele", cloud.modele_par_defaut("anthropic")),
                    "qualite": reglage(
                        "anthropic.modele_qualite",
                        cloud.modele_par_defaut("anthropic", qualite=True)),
                },
            },
            "modeles": {
                "openai": modeles_openai,
                "anthropic": [{"nom": n, "role": "Configure dans Jarvis",
                                "accessible": None} for n in modeles_anthropic],
            },
            "openai_joignable": bool(openai.get("joignable")),
        },
        "local": {
            "modele": local_actif,
            "modeles": locaux,
            "joignable": panneau._ollama_joignable(),
        },
        "voix": {
            "moteur": reglage("tts.moteur", "auto"),
            "elevenlabs_voix": reglage("elevenlabs.voix", ""),
            "elevenlabs_modele": reglage("elevenlabs.modele", "eleven_flash_v2_5"),
            "elevenlabs": eleven,
            "moteurs": ["auto", "elevenlabs", "piper", "kokoro", "windows"],
            "modeles_elevenlabs": ["eleven_flash_v2_5", "eleven_multilingual_v2"],
        },
        "cerveau": panneau.etat_cerveau(),
        "panneau_url": f"http://127.0.0.1:{int(reglage('serveur.port', 8790))}/panneau",
    }


def _appliquer_controle(donnees):
    """Applique une action whitelistée du HUD et renvoie un resultat JSON."""
    from core import panneau

    action = str((donnees or {}).get("action", "")).strip().lower()
    if action == "mode":
        resultat = panneau._definir_reglage("mode", donnees.get("valeur", ""))
    elif action == "cerveau":
        resultat = panneau.definir_cerveau(donnees.get("valeur", ""))
    elif action == "modele_local":
        resultat = panneau._definir_actif("local", str(donnees.get("modele", "")).strip())
    elif action == "modele_cloud":
        resultat = panneau._definir_actif(
            "cloud", str(donnees.get("modele", "")).strip(),
            profil=str(donnees.get("profil", "hybride")).strip().lower(),
            fournisseur=str(donnees.get("fournisseur", "openai")).strip().lower())
    elif action == "moteur_voix":
        resultat = panneau._definir_reglage("tts.moteur", donnees.get("valeur", ""))
    elif action == "voix_elevenlabs":
        resultat = panneau._definir_reglage(
            "elevenlabs.voix", donnees.get("valeur", ""))
    elif action == "modele_elevenlabs":
        resultat = panneau._definir_reglage(
            "elevenlabs.modele", donnees.get("valeur", ""))
    elif action == "tester_voix":
        from core import voix
        threading.Thread(
            target=voix.parler,
            args=("Test de la voix Jarvis. Tout fonctionne.",),
            daemon=True,
            name="hud-test-voix",
        ).start()
        resultat = {"ok": True, "message": "Test vocal lance."}
    elif action == "doigts":
        # Bouton « Doigts » du HUD : la webcam suit les doigts (tracker local isole).
        from core import gestes
        if bool(donnees.get("valeur")):
            message = gestes.demarrer_doigts()
            return {"ok": gestes.actif(), "message": message}
        return {"ok": True, "message": gestes.arreter()}
    else:
        return {"ok": False, "message": "Controle inconnu."}

    if resultat.get("ok") and action != "tester_voix":
        _synchroniser_controles()
    return resultat


def _etat_hud_spotify(inclure_playlists=False):
    from tools import spotify
    return spotify.etat_hud_spotify(inclure_playlists=inclure_playlists)


def _commander_hud_spotify(donnees):
    from tools import spotify

    if not isinstance(donnees, dict) or set(donnees) - {
            "action", "playlist_id", "appareil_id", "valeur"}:
        return {"ok": False, "message": "Commande Spotify invalide."}
    action = donnees.get("action")
    if not isinstance(action, str):
        return {"ok": False, "message": "Commande Spotify invalide."}
    playlist_id = donnees.get("playlist_id", "")
    appareil_id = donnees.get("appareil_id", "")
    if (not isinstance(playlist_id, str) or len(playlist_id) > 256
            or not isinstance(appareil_id, str) or len(appareil_id) > 256):
        return {"ok": False, "message": "Identifiant Spotify invalide."}
    valeur = donnees.get("valeur")
    if action == "favori" and not isinstance(valeur, bool):
        return {"ok": False, "message": "État favori invalide."}
    if action == "playlist" and valeur is not None and not (
            isinstance(valeur, str) and re.fullmatch(r"spotify:track:[A-Za-z0-9]{1,64}", valeur)):
        return {"ok": False, "message": "Titre de départ invalide."}
    if action == "volume" and (
            isinstance(valeur, bool) or not isinstance(valeur, int)
            or not 0 <= valeur <= 100):
        return {"ok": False, "message": "Volume invalide."}
    if action == "position" and (
            isinstance(valeur, bool) or not isinstance(valeur, int)
            or not 0 <= valeur <= 24 * 60 * 60 * 1000):
        return {"ok": False, "message": "Position de lecture invalide."}
    return spotify.commander_hud_spotify(
        action, playlist_id=playlist_id, appareil_id=appareil_id, valeur=valeur)


def _etat_hud_lecteur():
    from tools import lecteur
    return lecteur.etat_hud()


def _commander_hud_lecteur(donnees):
    from tools import lecteur

    if not isinstance(donnees, dict) or not isinstance(donnees.get("action"), str):
        return {"ok": False, "message": "Commande mpv invalide."}
    action = donnees["action"]
    champs_autorises = {
        "creer_playlist": {"action", "nom"},
        "supprimer_playlist": {"action", "playlist_id"},
        "ajouter_piste": {"action", "playlist_id", "recherche"},
        "ajouter_en_cours": {"action", "playlist_id"},
        "supprimer_piste": {"action", "playlist_id", "piste_id"},
        "lire_playlist": {"action", "playlist_id"},
        "lire_piste": {"action", "playlist_id", "piste_id"},
        "pause": {"action"},
        "reprendre": {"action"},
        "suivant": {"action", "playlist_id"},
        "precedent": {"action", "playlist_id"},
        "stop": {"action"},
    }
    champs_obligatoires = {
        "creer_playlist": {"action", "nom"},
        "supprimer_playlist": {"action", "playlist_id"},
        "ajouter_piste": {"action", "playlist_id", "recherche"},
        "ajouter_en_cours": {"action", "playlist_id"},
        "supprimer_piste": {"action", "playlist_id", "piste_id"},
        "lire_playlist": {"action", "playlist_id"},
        "lire_piste": {"action", "playlist_id", "piste_id"},
        "pause": {"action"},
        "reprendre": {"action"},
        "suivant": {"action"},
        "precedent": {"action"},
        "stop": {"action"},
    }
    cles = set(donnees)
    if action not in champs_autorises or not (champs_obligatoires[action] <= cles <= champs_autorises[action]):
        return {"ok": False, "message": "Commande mpv invalide."}
    for cle, limite in (("nom", 60), ("recherche", 300),
                        ("playlist_id", 64), ("piste_id", 32)):
        if cle in donnees and (
                not isinstance(donnees[cle], str) or len(donnees[cle]) > limite):
            return {"ok": False, "message": f"Valeur « {cle} » invalide."}
    if "playlist_id" in donnees and not re.fullmatch(
            r"(?:favoris|travail|[a-f0-9]{32})", donnees["playlist_id"]):
        return {"ok": False, "message": "Identifiant de playlist mpv invalide."}
    if "piste_id" in donnees and not re.fullmatch(r"[a-f0-9]{32}", donnees["piste_id"]):
        return {"ok": False, "message": "Identifiant de titre mpv invalide."}
    try:
        if action == "creer_playlist":
            resultat = lecteur.creer_playlist(donnees["nom"])
            message = f"Playlist « {resultat['nom']} » créée."
        elif action == "supprimer_playlist":
            lecteur.supprimer_playlist(donnees["playlist_id"])
            message = "Playlist supprimée."
        elif action == "ajouter_piste":
            resultat = lecteur.ajouter_piste(
                donnees["playlist_id"], donnees["recherche"])
            message = f"« {resultat['titre']} » ajouté à la playlist."
        elif action == "ajouter_en_cours":
            resultat = lecteur.ajouter_morceau_en_cours(donnees["playlist_id"])
            message = f"« {resultat['titre']} » ajouté à la playlist."
        elif action == "supprimer_piste":
            lecteur.supprimer_piste(donnees["playlist_id"], donnees["piste_id"])
            message = "Titre supprimé de la playlist."
        elif action == "lire_playlist":
            message = lecteur.lire_playlist(donnees["playlist_id"])
        elif action == "lire_piste":
            message = lecteur.lire_piste_playlist(
                donnees["playlist_id"], donnees["piste_id"])
        else:
            if "playlist_id" in donnees:
                message = lecteur.commande_transport(action, playlist_id=donnees.get("playlist_id"))
            else:
                message = lecteur.commande_transport(action)
            if not message:
                return {"ok": False, "message": "Aucune lecture mpv n'est en cours."}
        return {"ok": True, "message": message}
    except ValueError as erreur:
        return {"ok": False, "message": str(erreur)}


def _interroger_cours_depose(nom, contenu):
    """Conserve un PDF local validé puis génère cinq questions avec Ollama."""
    nom = str(nom or "")
    if (len(nom) > 124 or not re.fullmatch(r"[\w .()-]{1,120}\.pdf", nom, re.I)
            or Path(nom).name != nom or "\\" in nom or "/" in nom):
        raise ValueError("Nom de fichier PDF invalide.")
    if not contenu or b"%PDF-" not in contenu[:1024]:
        raise ValueError("Le fichier déposé n'est pas un PDF valide.")
    _DOSSIER_COURS.mkdir(parents=True, exist_ok=True)
    destination = _DOSSIER_COURS / f"{uuid.uuid4().hex}-{nom}"
    destination.write_bytes(contenu)
    from tools.etude import _charger, generer_questions
    texte, chemin, erreur = _charger(str(destination))
    if chemin is None:
        raise RuntimeError(erreur)
    return generer_questions(texte, nom, 5)


def _extraire_document_depose(nom, contenu):
    """Extrait localement le texte d'un document joint, sans conserver le fichier."""
    nom = str(nom or "")
    extension = Path(nom).suffix.lower()
    from core.fichiers_locaux import EXTENSIONS
    types_acceptes = {"pdf", "word", "texte", "image"}
    extensions_image = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp",
                        ".tif", ".tiff", ".ico", ".jfif"}
    nom_invalide = (
        not nom or len(nom) > 255 or nom in {".", ".."}
        or Path(nom).name != nom or "\\" in nom or "/" in nom
        or any(ord(caractere) < 32 for caractere in nom)
        or not Path(nom).stem
    )
    if nom_invalide:
        raise ValueError("Nom de fichier invalide.")
    type_document = next(
        (type_nom for type_nom, extensions in EXTENSIONS.items()
         if extension in extensions), "")
    if type_document not in types_acceptes or (
            type_document == "image" and extension not in extensions_image):
        raise ValueError(
            f"Format {extension or 'sans extension'} non pris en charge. "
            "Formats acceptés : PDF, Word (.docx/.docm/.dotx), texte "
            "(.txt/.md/.csv/.log/.rtf) et images PNG, JPEG, GIF, BMP, WebP ou TIFF."
        )
    if not contenu or len(contenu) > LIMITE_DOCUMENT_OCTETS:
        raise ValueError("Fichier vide ou supérieur à 100 Mo.")
    fichier_temporaire = None
    try:
        with tempfile.NamedTemporaryFile(suffix=extension, delete=False) as fichier:
            fichier.write(contenu)
            fichier_temporaire = Path(fichier.name)
        from core import fichiers_locaux
        fichiers_locaux.DERNIERE_OCR["resultat"] = None
        texte, _ = fichiers_locaux._extraire_texte(fichier_temporaire)
        if not texte.strip():
            raise ValueError("Ce document ne contient pas de texte exploitable.")
        limite = 21000
        ocr = fichiers_locaux.DERNIERE_OCR.get("resultat")
        avertissements = []
        if ocr and ocr.pages_lues < ocr.pages:
            avertissements.append(
                f"OCR partiel : {ocr.pages_lues} page(s) lue(s) sur {ocr.pages}."
            )
        if ocr and ocr.confiance < 60:
            avertissements.append(
                f"Qualité OCR faible ({ocr.confiance:.0f} %), vérifie le texte reconnu."
            )
        tronque = len(texte) > limite or bool(
            ocr and ocr.pages_lues < ocr.pages)
        return texte[:limite], tronque, " ".join(avertissements)
    except ImportError as erreur:
        raise RuntimeError(
            f"Bibliothèque manquante pour lire ce document : {erreur.name or erreur}."
        ) from erreur
    finally:
        if fichier_temporaire is not None:
            fichier_temporaire.unlink(missing_ok=True)


# ---------------------------------------------------------------- serveur


class _Poignee(BaseHTTPRequestHandler):
    """Sert la page et le flux SSE. Le reste renvoie 404."""

    def log_message(self, *args):
        pass  # pas de bruit dans la console

    def _locale(self):
        """Poste local, Host local (anti DNS rebinding) : sinon 403. Vaut aussi pour
        le flux /flux, qui diffuse les phrases et reponses de Jarvis."""
        from core.http_local import requete_locale
        if requete_locale(self.client_address[0], self.headers):
            return True
        self._json({"ok": False, "message": "Acces local uniquement."}, 403)
        return False

    def do_GET(self):
        if not self._locale():
            return
        chemin = self.path.split("?", 1)[0]
        if chemin == "/flux":
            self._flux()
        elif chemin == "/api/controle":
            self._controle_etat()
        elif chemin == "/api/lecteur":
            try:
                self._json(_etat_hud_lecteur())
            except (OSError, RuntimeError, ValueError) as erreur:
                self._json({"ok": False, "message": str(erreur)[:160]}, 500)
        elif chemin == "/api/spotify":
            from urllib.parse import parse_qs, urlsplit
            requete = parse_qs(urlsplit(self.path).query)
            inclure_playlists = requete.get("playlists", [""])[0] == "1"
            try:
                if "pistes" in requete:                 # contenu d'une playlist
                    from tools import spotify
                    self._json(spotify.pistes_playlist(requete["pistes"][0]))
                    return
                self._json(_etat_hud_spotify(inclure_playlists))
            except Exception as e:
                from tools.spotify import message_erreur_spotify
                self._json({"ok": False, "message": message_erreur_spotify(e)}, 502)
        elif chemin in ("/", "/index.html"):
            self._page(_page_interface())
        elif chemin in ("/hud.html", "/classique"):
            self._page(_FICHIER_HTML)
        elif chemin == "/stark":
            self._page(_PAGE_STARK)
        elif chemin in _POLICES:
            self._police(_POLICES[chemin])
        elif chemin == "/cad":
            self._fichier(_PAGE_CAD, "text/html; charset=utf-8")
        elif chemin in _THREE:
            self._fichier(_THREE[chemin], "text/javascript; charset=utf-8")
        elif chemin == "/cad/apercu.stl":
            from tools import cad
            self._fichier(cad.chemin_apercu(), "model/stl", cache=False)
        elif re.fullmatch(r"/cad/apercu/\d{1,2}\.stl", chemin):
            # Composant N d'une maquette : seul un numero est accepte, jamais un chemin.
            from tools import cad
            numero = int(chemin.rsplit("/", 1)[1].split(".")[0])
            self._fichier(cad.chemin_apercu(numero), "model/stl", cache=False)
        elif chemin == "/api/projets":
            self._json(_projets_hud())
        elif chemin == "/api/cad/etat":
            from tools import cad
            self._json(cad.etat_public())
        elif chemin == "/image":
            self._fichier(_PAGE_IMAGE, "text/html; charset=utf-8")
        elif chemin == "/quotidien":
            self._fichier(_PAGE_QUOTIDIEN, "text/html; charset=utf-8")
        elif chemin == "/schema":
            self._fichier(_PAGE_SCHEMA, "text/html; charset=utf-8")
        elif chemin == "/api/schema/etat":
            from tools import schema_electronique
            self._json(schema_electronique.etat_public())
        elif chemin.startswith("/schema/fichier/"):
            # Seul un nom de fichier .svg sur (lettres, chiffres, . _ -) d'output/schemas est servi.
            from tools import schema_electronique
            nom = chemin[len("/schema/fichier/"):]
            self._fichier(schema_electronique.chemin_schema(nom), "image/svg+xml")
        elif chemin == "/api/quotidien/etat":
            from tools import quotidien
            self._json(quotidien.etat_public())
        elif chemin == "/api/image/etat":
            from tools import images
            self._json(images.etat_public())
        elif chemin.startswith("/image/fichier/"):
            # Seul un nom de fichier sur (lettres, chiffres, . _ -) d'output/images est servi.
            from tools import images
            nom = chemin[len("/image/fichier/"):]
            fichier = images.chemin_image(nom)
            self._fichier(fichier, images.TYPES.get(Path(nom).suffix.lower(), "image/jpeg"))
        elif chemin == "/api/lecteur/miniature":
            # Miniature YouTube d'un titre de playlist locale : redirection vers l'image
            # publique (identifiant resolu une fois puis garde), 404 sinon.
            from urllib.parse import parse_qs, urlsplit
            from tools import lecteur
            requete = parse_qs(urlsplit(self.path).query)
            playlist_id = requete.get("playlist", [""])[0]
            piste_id = requete.get("piste", [""])[0]
            if not (re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", playlist_id)
                    and re.fullmatch(r"[a-f0-9]{32}", piste_id)):
                self.send_error(400)
                return
            adresse = lecteur.miniature_piste(playlist_id, piste_id)
            if not adresse:
                self.send_error(404)
                return
            self.send_response(302)
            self.send_header("Location", adresse)
            self.send_header("Cache-Control", "private, max-age=86400")
            self.end_headers()
        elif chemin in ("/api/vision/capture.png", "/api/vision/capture.jpg"):
            # Derniere capture d'ecran, gardee en memoire par tools/ecran (jamais sur disque).
            from tools import ecran
            corps = ecran.derniere_capture_jpeg()
            if not corps:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(corps)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "SAMEORIGIN")
            self.end_headers()
            self.wfile.write(corps)
        else:
            self.send_error(404)

    def do_POST(self):
        chemin = self.path.split("?", 1)[0]
        if chemin not in ("/api/controle", "/api/cad/valider", "/api/etude/cours",
                          "/api/document", "/api/message", "/api/spotify", "/api/lecteur", "/api/confirmation_cloud"):
            self.send_error(404)
            return
        limites = {"/api/etude/cours": LIMITE_DOCUMENT_OCTETS,
                   "/api/document": LIMITE_DOCUMENT_OCTETS,
                   "/api/message": 140 * 1024}
        limite = limites.get(chemin, 8192)
        try:
            taille = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            taille = 0
        # Lire le corps AVANT toute reponse : sous Windows, fermer une connexion qui
        # contient encore des donnees non lues la reinitialise (le client recevrait
        # une erreur reseau au lieu du refus 403/415).
        corps = self.rfile.read(taille) if 0 < taille <= limite else b""
        if not self._locale():
            return
        # L'en-tete custom provoque un preflight pour toute page tierce : sans
        # reponse CORS, un site visite dans le navigateur ne peut pas modifier Jarvis.
        if self.headers.get("X-Jarvis-HUD") != "1":
            self._json({"ok": False, "message": "Requete HUD invalide."}, 403)
            return
        if taille > limite:
            message = ("Le fichier dépasse la limite de 100 Mo." if chemin in
                       ("/api/etude/cours", "/api/document") else
                       "La requête dépasse la limite autorisée.")
            self._json({"ok": False, "message": message}, 413)
            return
        if taille <= 0:
            self._json({"ok": False, "message": "Fichier vide ou taille invalide."}, 400)
            return
        if chemin == "/api/document":
            if not self.headers.get("Content-Type", "").lower().startswith(
                    "application/octet-stream"):
                self._json({"ok": False, "message": "Contenu binaire requis."}, 415)
                return
            from urllib.parse import parse_qs, urlsplit
            nom = parse_qs(urlsplit(self.path).query).get("nom", [""])[0]
            try:
                texte, tronque, avertissement = _extraire_document_depose(nom, corps)
                self._json({"ok": True, "nom": nom, "texte": texte,
                            "tronque": tronque, "avertissement": avertissement})
            except ValueError as erreur:
                self._json({"ok": False, "message": str(erreur)}, 400)
            except (OSError, RuntimeError) as erreur:
                self._json({"ok": False, "message": str(erreur)}, 422)
            return
        if chemin == "/api/message":
            if "application/json" not in self.headers.get("Content-Type", "").lower():
                self._json({"ok": False, "message": "Corps JSON requis."}, 415)
                return
            try:
                donnees = json.loads(corps.decode("utf-8"))
                if (not isinstance(donnees, dict)
                        or set(donnees) not in ({"message"}, {"message", "affichage"})):
                    raise ValueError("Format de message invalide.")
                _ajouter_commande(donnees["message"], donnees.get("affichage"))
                self._json({"ok": True, "message": "Demande transmise à Jarvis."}, 202)
            except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RuntimeError) as erreur:
                self._json({"ok": False, "message": str(erreur)}, 400)
            return
        if chemin == "/api/spotify":
            if "application/json" not in self.headers.get("Content-Type", "").lower():
                self._json({"ok": False, "message": "Corps JSON requis."}, 415)
                return
            try:
                donnees = json.loads(corps.decode("utf-8"))
                resultat = _commander_hud_spotify(donnees)
                self._json(resultat, 200 if resultat.get("ok") else 400)
            except (UnicodeDecodeError, json.JSONDecodeError) as e:
                self._json({"ok": False, "message": f"JSON invalide : {str(e)[:100]}"}, 400)
            except Exception as e:
                from tools.spotify import message_erreur_spotify
                self._json({"ok": False, "message": message_erreur_spotify(e)}, 502)
            return
        if chemin == "/api/lecteur":
            if "application/json" not in self.headers.get("Content-Type", "").lower():
                self._json({"ok": False, "message": "Corps JSON requis."}, 415)
                return
            try:
                donnees = json.loads(corps.decode("utf-8"))
                resultat = _commander_hud_lecteur(donnees)
                self._json(resultat, 200 if resultat.get("ok") else 400)
            except (UnicodeDecodeError, json.JSONDecodeError) as erreur:
                self._json({"ok": False, "message": f"JSON invalide : {str(erreur)[:100]}"}, 400)
            except (OSError, RuntimeError) as erreur:
                self._json({"ok": False, "message": str(erreur)[:160]}, 502)
            return
        if chemin == "/api/confirmation_cloud":
            # Bouton Oui/Non du bandeau Cloud : debloque la demande en attente.
            from core import llm
            try:
                reponse = json.loads(corps.decode("utf-8")).get("reponse")
            except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
                reponse = None
            if reponse not in ("oui", "non"):
                self._json({"ok": False, "message": "Réponse attendue : oui ou non."}, 400)
                return
            if not llm.attente_confirmation_cloud():
                self._json({"ok": False, "message": "Aucune demande cloud en attente."}, 409)
                return
            accepte = llm.resoudre_confirmation_cloud(reponse == "oui")
            self._json({"ok": True, "message": "Cloud accepté." if accepte else "Je reste en local."})
            return
        if chemin == "/api/etude/cours":
            if self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() \
                    != "application/pdf":
                self._json({"ok": False, "message": "Seuls les fichiers PDF sont acceptés."}, 415)
                return
            from urllib.parse import parse_qs, urlsplit
            nom = parse_qs(urlsplit(self.path).query).get("nom", [""])[0]
            try:
                message = _interroger_cours_depose(nom, corps)
                self._json({"ok": True, "message": message})
            except ValueError as erreur:
                self._json({"ok": False, "message": str(erreur)}, 400)
            except (OSError, RuntimeError) as erreur:
                self._json({"ok": False, "message": str(erreur)}, 502)
            return
        if "application/json" not in self.headers.get("Content-Type", "").lower():
            self._json({"ok": False, "message": "Corps JSON requis."}, 415)
            return
        if taille <= 0 or taille > 8192:
            self._json({"ok": False, "message": "Taille de requete invalide."}, 400)
            return
        try:
            donnees = json.loads(corps.decode("utf-8"))
            if chemin == "/api/cad/valider":
                from tools import cad
                ok, message = cad.valider()
                resultat = {"ok": ok, "message": message}
            else:
                resultat = _appliquer_controle(donnees)
            self._json(resultat, 200 if resultat.get("ok") else 400)
        except Exception as e:
            self._json({"ok": False, "message": str(e)[:160]}, 500)

    def _controle_etat(self):
        if self.client_address[0] not in {"127.0.0.1", "::1"}:
            self._json({"ok": False, "message": "Acces local uniquement."}, 403)
            return
        try:
            self._json(_etat_controles())
        except Exception as e:
            self._json({"ok": False, "message": str(e)[:160]}, 500)

    def _json(self, donnees, statut=200):
        corps = json.dumps(donnees, ensure_ascii=False).encode("utf-8")
        self.send_response(statut)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(corps)))
        self.end_headers()
        self.wfile.write(corps)

    def _page(self, fichier=None):
        fichier = fichier or _FICHIER_HTML
        try:
            corps = fichier.read_bytes()
        except OSError:
            self.send_error(500, f"{fichier.name} introuvable")
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(corps)))
        # Jamais de version perimee : un rechargement prend toujours la page a jour.
        self.send_header("Cache-Control", "no-store")
        # SAMEORIGIN : le HUD Stark affiche ces pages dans ses fenetres ; un site
        # tiers ne peut toujours pas les encadrer (detournement de clics).
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.end_headers()
        self.wfile.write(corps)

    def _fichier(self, fichier, type_contenu, cache=True):
        """Sert un fichier de la liste fermee ci-dessus (jamais un chemin de la requete)."""
        try:
            corps = Path(fichier).read_bytes() if fichier else None
        except OSError:
            corps = None
        if corps is None:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", type_contenu)
        self.send_header("Content-Length", str(len(corps)))
        self.send_header("Cache-Control", "max-age=86400" if cache else "no-store")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.end_headers()
        self.wfile.write(corps)

    def _police(self, fichier):
        try:
            corps = fichier.read_bytes()
        except OSError:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "font/woff2")
        self.send_header("Content-Length", str(len(corps)))
        self.send_header("Cache-Control", "max-age=86400")
        self.end_headers()
        self.wfile.write(corps)

    def _flux(self):
        """Une connexion SSE = une file dediee, videe jusqu'a la deconnexion."""
        fil = queue.Queue(maxsize=200)
        stark = "interface=stark" in self.path
        with _VERROU:
            _CLIENTS.add(fil)
            if stark:
                _CLIENTS_STARK.add(fil)

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        try:
            # Instantane : etat courant puis historique recent, pour qu'un
            # onglet qui arrive (ou revient) soit tout de suite a jour.
            self._pousser({"t": "etat", "v": _ETAT["etat"]})
            self._pousser({"t": "niveau", "v": _ETAT["niveau"]})
            self._pousser({"t": "config", "modele": _ETAT["modele"],
                           "stt": _ETAT["stt"]})
            if _ETAT.get("routage"):
                self._pousser({"t": "routage", "v": _ETAT["routage"]})
            if _ETAT.get("phrase_reveil"):
                self._pousser({"t": "reveil", "phrase": _ETAT["phrase_reveil"]})
            if _ETAT.get("lecture"):
                self._pousser({"t": "lecture", **_ETAT["lecture"]})
            if _ETAT.get("budget"):
                b = _ETAT["budget"]
                self._pousser({"t": "budget", "cout": b["cout"],
                               "plafond": b["plafond"], "pct": b["pct"]})
            if _ETAT.get("hermes"):
                h = _ETAT["hermes"]
                self._pousser({"t": "hermes", "taches": h["taches"],
                               "tokens": h["tokens"]})
            self._pousser({"t": "micro", "v": _ETAT.get("micro", False)})
            self._pousser({"t": "focus", "v": _ETAT.get("focus", False)})
            if _ETAT.get("telemetrie"):
                self._pousser({"t": "telemetrie", "v": _ETAT["telemetrie"]})
            for evenement in list(_HISTORIQUE):
                self._pousser(evenement)

            # Flux continu. Le timeout sert a envoyer un battement de coeur
            # qui garde la connexion (et detecte les clients partis).
            while True:
                try:
                    donnees = fil.get(timeout=15)
                    self._ecrire(donnees)
                except queue.Empty:
                    self.wfile.write(b": battement\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass  # l'onglet a ete ferme
        finally:
            with _VERROU:
                _CLIENTS.discard(fil)
                _CLIENTS_STARK.discard(fil)

    def _pousser(self, evenement):
        self._ecrire(json.dumps(evenement, ensure_ascii=False))

    def _ecrire(self, donnees):
        self.wfile.write(b"data: " + donnees.encode("utf-8") + b"\n\n")
        self.wfile.flush()


def _projets_hud():
    """Projets actifs pour le panneau du HUD : nom, statut, prochaine etape, avancement."""
    try:
        from core import projets
        liste = []
        for p in projets.charger().values():
            if p.get("statut") == "termine":
                continue
            etapes = p.get("etapes") or []
            faites = sum(1 for e in etapes if e.get("fait"))
            liste.append({"nom": p.get("nom", ""), "statut": p.get("statut", ""),
                          "maj": p.get("maj", ""),
                          "suite": next((e["texte"] for e in etapes if not e.get("fait")), ""),
                          "avance": round(faites / len(etapes), 2) if etapes else 0.0})
        liste.sort(key=lambda p: p["maj"], reverse=True)
        return {"ok": True, "projets": liste[:6]}
    except Exception as e:
        return {"ok": False, "projets": [], "message": str(e)[:160]}


def _mesures_latence():
    """Latences medianes mesurees pendant la session (core/diagnostic.py), en secondes."""
    try:
        from core import diagnostic
        return {"premier_son": diagnostic.mediane("premier_son"), "stt": diagnostic.mediane("stt")}
    except Exception:
        return {}


def _boucle_telemetrie():
    """Diffuse en continu la télémétrie matérielle (CPU, RAM, GPU) vers le HUD."""
    from core import telemetrie
    while True:
        try:
            donnees = telemetrie.recuperer_telemetrie()
            donnees["mesures"] = _mesures_latence()
            with _VERROU:
                _ETAT["telemetrie"] = donnees
            _diffuser({"t": "telemetrie", "v": donnees})
        except Exception as e:
            LOG.debug("Erreur télémétrie HUD : %s", e)
        time.sleep(1.5)


class _Serveur(ThreadingHTTPServer):
    """Serveur HUD silencieux sur les deconnexions clientes (onglet ferme/rechargé)."""
    daemon_threads = True

    def handle_error(self, request, client_address):
        import sys
        if isinstance(sys.exc_info()[1], (ConnectionError, OSError)):
            return  # deconnexion normale : pas de traceback dans la console
        super().handle_error(request, client_address)


def demarrer(ouvrir=True, fenetre="navigateur", ecran=None):
    """Lance le serveur dans un thread daemon et ouvre l'affichage.

    fenetre="app" ouvre une fenetre dediee (Brave, sinon Edge, en mode application,
    sans onglets), que mettre_au_premier_plan() retrouve a coup sur ;
    "navigateur" ouvre un onglet classique. ecran (mode app) : index de l'ecran
    ou placer la fenetre, 0 = principal puis de gauche a droite, comme l'overlay.
    Sans effet si le serveur tourne deja. Renvoie l'instance du serveur.
    """
    global _SERVEUR, _MODE_FENETRE, _ECRAN
    if _SERVEUR is not None:
        return _SERVEUR
    _MODE_FENETRE = "app" if str(fenetre).lower() == "app" else "navigateur"
    try:
        _ECRAN = int(ecran) if ecran is not None and str(ecran).strip() != "" else None
    except (TypeError, ValueError):
        _ECRAN = None

    _SERVEUR = _Serveur(("127.0.0.1", PORT), _Poignee)
    _SERVEUR.daemon_threads = True

    thread = threading.Thread(target=_SERVEUR.serve_forever, daemon=True)
    thread.start()

    thread_telem = threading.Thread(target=_boucle_telemetrie, daemon=True, name="hud-telemetrie")
    thread_telem.start()

    print(f"HUD sur http://127.0.0.1:{PORT}/")
    if ouvrir:
        ouvrir_fenetre()
    return _SERVEUR


# ---------------------------------------------------------------- fenetre


def _navigateur_application():
    """Brave, sinon Edge (present sur Windows 11), capables d'une fenetre --app."""
    from core.ouvrir_web import brave_exe
    candidats = [
        brave_exe(),
        shutil.which("msedge"),
        os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
    ]
    return next((c for c in candidats if c and os.path.isfile(c)), None)


def commande_fenetre_app(executable):
    """Ligne de commande d'une fenetre dediee, sans onglets ni barre d'adresse."""
    return [executable, f"--app=http://127.0.0.1:{PORT}/"]


def ouvrir_fenetre():
    """Ouvre l'affichage du HUD selon le mode choisi au demarrage."""
    global _DERNIERE_OUVERTURE
    _DERNIERE_OUVERTURE = time.monotonic()
    if _MODE_FENETRE == "app" and sys.platform == "win32":
        executable = _navigateur_application()
        if executable:
            try:
                subprocess.Popen(commande_fenetre_app(executable), close_fds=True)
                if _ECRAN is not None:
                    threading.Thread(target=_placer_apres_ouverture, daemon=True).start()
                return
            except OSError:
                pass
    try:
        webbrowser.open(f"http://127.0.0.1:{PORT}/")
    except Exception:
        pass


def _user32():
    """API Windows des fenetres, avec des signatures 64 bits explicites."""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    user32.MonitorFromWindow.restype = wintypes.HANDLE
    user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    return user32


def trouver_fenetres(titre=TITRE_FENETRE):
    """Fenetres visibles (y compris reduites) dont le titre contient `titre`. Lecture seule."""
    if sys.platform != "win32":
        return []
    import ctypes
    from ctypes import wintypes
    user32 = _user32()
    trouvees = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def examiner(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            longueur = user32.GetWindowTextLengthW(hwnd)
            if longueur:
                tampon = ctypes.create_unicode_buffer(longueur + 1)
                user32.GetWindowTextW(hwnd, tampon, longueur + 1)
                if titre in tampon.value:
                    trouvees.append(hwnd)
        return True

    user32.EnumWindows(examiner, 0)
    return trouvees


def zones_ecrans():
    """Zones utiles (sans barre des taches) des ecrans, dans l'ordre de l'overlay :
    l'ecran principal d'abord, puis les autres de gauche a droite."""
    if sys.platform != "win32":
        return []
    import ctypes
    from ctypes import wintypes

    class InfosEcran(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

    user32 = _user32()
    ecrans = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HANDLE, wintypes.HDC,
                        ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
    def examiner(hmon, _hdc, _rect, _donnee):
        infos = InfosEcran()
        infos.cbSize = ctypes.sizeof(InfosEcran)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(infos)):
            m, w = infos.rcMonitor, infos.rcWork
            ecrans.append(((m.left, m.top), (w.left, w.top, w.right, w.bottom)))
        return True

    user32.EnumDisplayMonitors(None, None, examiner, 0)
    ecrans.sort(key=lambda e: (e[0] != (0, 0), e[0][0], e[0][1]))
    return [zone for _, zone in ecrans]


def placer_sur_ecran(hwnd, index):
    """Place la fenetre sur toute la zone utile de l'ecran demande, sans l'activer."""
    zones = zones_ecrans()
    if not 0 <= index < len(zones):
        return False
    gauche, haut, droite, bas = zones[index]
    user32 = _user32()
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 4)                       # SW_SHOWNOACTIVATE
    sans_bouger_l_ordre = 0x0004 | 0x0010 | 0x0040       # NOZORDER|NOACTIVATE|SHOWWINDOW
    return bool(user32.SetWindowPos(hwnd, None, gauche, haut, droite - gauche,
                                    bas - haut, sans_bouger_l_ordre))


def _placer_apres_ouverture(delai_max=15.0):
    """Attend la fenetre qui vient d'etre ouverte puis la place sur l'ecran choisi.

    Le navigateur restaure parfois sa derniere position juste apres l'ouverture :
    le placement est refait une fois, deux secondes plus tard."""
    fin = time.monotonic() + delai_max
    while time.monotonic() < fin and not trouver_fenetres():
        time.sleep(0.25)
    for attente in (0.5, 2.0):
        time.sleep(attente)
        for hwnd in trouver_fenetres():
            placer_sur_ecran(hwnd, _ECRAN)


def _plein_ecran_au_premier_plan(user32):
    """Vrai si la fenetre active occupe tout son ecran (jeu, video, presentation)."""
    import ctypes
    from ctypes import wintypes

    class InfosEcran(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

    active = user32.GetForegroundWindow()
    if not active:
        return False
    classe = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(active, classe, 64)
    if classe.value in ("Progman", "WorkerW"):   # le bureau n'est pas du plein ecran
        return False
    cadre = wintypes.RECT()
    user32.GetWindowRect(active, ctypes.byref(cadre))
    infos = InfosEcran()
    infos.cbSize = ctypes.sizeof(InfosEcran)
    user32.GetMonitorInfoW(user32.MonitorFromWindow(active, 2), ctypes.byref(infos))
    ecran = infos.rcMonitor
    return (cadre.left <= ecran.left and cadre.top <= ecran.top
            and cadre.right >= ecran.right and cadre.bottom >= ecran.bottom)


def mettre_au_premier_plan():
    """Fait passer la fenetre du HUD devant les autres, sans lui donner le clavier.

    Sert d'accuse visuel au mot d'activation. Ne s'affiche jamais par-dessus une
    application en plein ecran ; une fenetre fermee est rouverte (mode app, une
    fois par minute au plus). Renvoie True si une fenetre a ete mise devant.
    """
    if sys.platform != "win32":
        return False
    fenetres = trouver_fenetres()
    if not fenetres:
        if (_MODE_FENETRE == "app"
                and time.monotonic() - _DERNIERE_OUVERTURE > _DELAI_REOUVERTURE):
            ouvrir_fenetre()
        return False
    user32 = _user32()
    if _plein_ecran_au_premier_plan(user32):
        return False
    sans_activer = 0x0001 | 0x0002 | 0x0010 | 0x0040   # NOSIZE|NOMOVE|NOACTIVATE|SHOWWINDOW
    for hwnd in fenetres:
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 4)                   # SW_SHOWNOACTIVATE : restaure sans activer
        user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, sans_activer)   # au-dessus de tout...
        user32.SetWindowPos(hwnd, -2, 0, 0, 0, 0, sans_activer)   # ...sans rester epinglee
    return True


# ---------------------------------------------------------------- demonstration


def _scenario():
    """Joue une conversation type en boucle pour tester le rendu."""
    import math

    demo(True)                                   # badge DEMO : rien n'est reel
    config("Claude · claude-haiku-4-5 (demo)", "whisper medium")
    routage("hybride")
    budget(0.27, 3.0, 0.09)
    hermes(0, 48213)

    tours = [
        ("allume la lumiere de la chambre",
         "allumer_lumiere", "chambre -> on",
         "C'est fait, la chambre est allumee."),
        ("mets le salon en bleu",
         "changer_couleur", "salon -> bleu",
         "Voila, le salon passe en bleu."),
        ("quelle heure est-il",
         "heure_et_date", "",
         "Il est vingt-deux heures dix, le mardi cinq aout."),
        ("baisse la chambre a trente pour cent",
         "regler_luminosite", "chambre -> 30%",
         "La chambre est reglee a trente pour cent."),
    ]

    pas = 0
    while True:
        for question, nom_outil, detail, reponse in tours:
            # Veille : le fond respire doucement.
            etat(VEILLE)
            for _ in range(24):
                pas += 1
                niveau(0.04 + 0.03 * (0.5 + 0.5 * math.sin(pas * 0.15)))
                time.sleep(0.05)

            # Ecoute : le niveau du micro grimpe pendant que l'on parle.
            etat(ECOUTE)
            dire_vous(question)
            for i in range(36):
                pas += 1
                base = 0.35 + 0.35 * abs(math.sin(i * 0.35))
                niveau(base + 0.1 * math.sin(pas * 0.9))
                time.sleep(0.045)
            niveau(0.05)

            # Reflexion : appel d'outil.
            etat(REFLEXION)
            if nom_outil:
                time.sleep(0.4)
                outil(nom_outil, detail)
            time.sleep(0.9)

            # Parole : reponse de l'assistant.
            etat(PAROLE)
            dire_jarvis(reponse)
            for i in range(30):
                pas += 1
                niveau(0.3 + 0.25 * abs(math.sin(pas * 0.6)))
                time.sleep(0.05)
            niveau(0.05)
            time.sleep(0.5)


if __name__ == "__main__":
    demarrer(fenetre="app")
    print("Scenario de demonstration en boucle. Ctrl+C pour quitter.")
    try:
        _scenario()
    except KeyboardInterrupt:
        print("\nArret.")
