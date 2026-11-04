"""Parler a Jarvis depuis Telegram, ou que l'on soit.

Jarvis va chercher les messages lui-meme (long polling) : aucun port ouvert, aucun tunnel.

Surete :
  - seul le compte telegram.utilisateur est ecoute, en conversation privee ; le reste est
    ignore sans reponse, pour ne pas reveler que le bot est actif ;
  - le modele ne voit que OUTILS_DISTANTS : lectures sures et rappels. Mail, appel, achat,
    fichiers, finances, memoire, micro, camera et domotique n'en font pas partie ;
  - chaque appel est revalide ici, meme si le modele tente un autre outil.
Telegram lit ces messages (un bot n'est pas chiffre de bout en bout) : rien de prive
ne doit y etre renvoye. Le jeton est dans l'adresse des requetes : il ne doit jamais
apparaitre dans un journal, d'ou _journal_sans_jeton et l'absence de texte d'exception.
"""
import collections
import datetime as dt
import html
import io
import logging
import re
import tempfile
import threading
import time
from pathlib import Path

import httpx

from core.config import reglage

LOG = logging.getLogger("jarvis.telegram")
API = "https://api.telegram.org"
ATTENTE = 50                 # secondes d'une ecoute longue
TEXTE_MAX = 3900             # limite Telegram : 4096
VOCAL_MAX_SECONDES = 120
VOCAL_MAX_OCTETS = 5_000_000
PERIME = 300                 # un ordre vieux de 5 minutes n'est plus execute
TOURS_MAX = 4
HISTORIQUE_MAX = 8
VOIX_MAX = 700                # caracteres lus en vocal ; le texte complet reste ecrit
BOUTONS = {"Notion du jour": ("notion_du_jour", {}), "Veille tech": ("veille_domaine", {}),
           "Mes rappels": ("mes_rappels", {}), "Mes tâches": ("afficher_taches", {})}
RACCOURCIS = {"/notion": "Notion du jour", "/veille": "Veille tech", "/rappels": "Mes rappels", "/taches": "Mes tâches"}
CLAVIER = {"keyboard": [[{"text": "Notion du jour"}, {"text": "Veille tech"}], [{"text": "Mes rappels"}, {"text": "Mes tâches"}]],
           "resize_keyboard": True, "is_persistent": True, "input_field_placeholder": "Écris ou envoie un vocal"}
COMMANDES = [{"command": "aide", "description": "Ce que je peux faire"}, {"command": "notion", "description": "La notion d'ingénierie du jour"},
             {"command": "veille", "description": "Les publications de ton domaine"},
             {"command": "rappels", "description": "Tes rappels"}, {"command": "taches", "description": "Ta liste de tâches"},
             {"command": "oubli", "description": "Efface la conversation en cours"}]
PRESENTATION = ("Ton assistant personnel, depuis ton téléphone. Écris-moi ou envoie un vocal : infos, météo, "
                "calculs, rappels et tâches.")
OUTILS_DISTANTS = frozenset({
    "interroger_api", "repondre_api", "chercher_web", "meteo", "heure_et_date", "calculer",
    "creer_rappel", "mes_rappels", "annuler_rappel", "ajouter_tache", "afficher_taches",
    "notion_du_jour", "veille_domaine",
})
AIDE = ("Écris-moi ou envoie un vocal, comme à la maison.\n\n"
        "Je peux chercher une info, te donner la météo, faire un calcul, gérer tes rappels et ta liste de tâches.\n\n"
        "Mails, appels, achats, fichiers et maison restent réservés au PC.\n\n"
        "/oubli efface notre conversation en cours.")
CONSIGNE = ("Tu es Jarvis, l'assistant personnel de l'utilisateur. Il t'ecrit depuis Telegram, loin de chez lui. "
            "Tu le tutoies, tu reponds en francais, en phrases courtes et naturelles, comme un proche. "
            "Utilise les outils pour tout fait, chiffre ou date : n'invente jamais. Pour le reste (mail, appel, "
            "achat, fichiers, maison), dis simplement que ca se fait au PC.")

_ETAT = {"thread": None, "transcrire": None, "arret": threading.Event()}
_HISTORIQUE = collections.deque(maxlen=HISTORIQUE_MAX)


def _journal_sans_jeton():
    """httpx ecrit l'adresse de chaque requete, jeton compris, au niveau INFO."""
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def _jeton():
    return str(reglage("telegram.token", "") or "").strip()


def _utilisateur():
    try:
        return int(reglage("telegram.utilisateur", 0) or 0)
    except (TypeError, ValueError):
        return 0


def configure():
    return bool(_jeton()) and _utilisateur() > 0


def _appeler(client, methode, delai=20, **donnees):
    reponse = client.post(f"{API}/bot{_jeton()}/{methode}", json=donnees, timeout=delai)
    if reponse.status_code == 401:
        raise PermissionError("jeton refuse")
    reponse.raise_for_status()
    return reponse.json().get("result")


def _riche(texte):
    """Le gras et le code du modele en vraie mise en forme, plutot que des asterisques."""
    texte = html.escape(texte, quote=False)
    texte = re.sub(r"```\w*\n?(.+?)```", r"<pre>\1</pre>", texte, flags=re.S)
    texte = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", texte)
    return re.sub(r"`([^`\n]+)`", r"<code>\1</code>", texte)


def envoyer(client, texte, **options):
    texte = str(texte or "").strip() or "Je n'ai rien à répondre."
    for debut in range(0, min(len(texte), TEXTE_MAX * 3), TEXTE_MAX):
        morceau = texte[debut:debut + TEXTE_MAX]
        try:
            _appeler(client, "sendMessage", chat_id=_utilisateur(), text=_riche(morceau), parse_mode="HTML", **options)
        except httpx.HTTPStatusError:      # balise coupee par le decoupage : on envoie en brut
            _appeler(client, "sendMessage", chat_id=_utilisateur(), text=morceau, **options)


def _vers_ogg(audio, frequence):
    """Voix de Jarvis au format des vocaux Telegram : Opus dans un conteneur Ogg."""
    import av
    tampon = io.BytesIO()
    trame = av.AudioFrame.from_ndarray(audio.reshape(1, -1), format="s16", layout="mono")
    trame.rate = int(frequence)
    with av.open(tampon, "w", format="ogg") as sortie:
        flux = sortie.add_stream("libopus", rate=48000)
        flux.layout = "mono"
        for paquet in flux.encode(trame):
            sortie.mux(paquet)
        for paquet in flux.encode(None):
            sortie.mux(paquet)
    return tampon.getvalue()


def envoyer_vocal(client, texte):
    """Repond a un vocal par un vocal. Le texte est deja parti : un echec ne perd rien."""
    from core.tts import prononcer, tts
    from core.util import parole_sans_code
    try:
        resultat = tts().synthetiser(prononcer(parole_sans_code(str(texte))[:VOIX_MAX]))
        if resultat is None:
            return False
        reponse = client.post(f"{API}/bot{_jeton()}/sendVoice", data={"chat_id": _utilisateur()},
                              files={"voice": ("reponse.ogg", _vers_ogg(*resultat), "audio/ogg")}, timeout=60)
        reponse.raise_for_status()
        return True
    except Exception as erreur:
        LOG.warning("telegram : reponse vocale impossible (%s)", type(erreur).__name__)
        return False


def notifier(texte):
    """Message spontane (rappel). Ne bloque ni n'interrompt jamais Jarvis."""
    if not configure() or not bool(reglage("telegram.rappels", True)):
        return

    def partir():
        try:
            with httpx.Client(trust_env=False) as client:
                envoyer(client, texte)
        except (httpx.HTTPError, PermissionError, ValueError) as erreur:
            LOG.warning("telegram : notification impossible (%s)", type(erreur).__name__)

    threading.Thread(target=partir, name="telegram-notification", daemon=True).start()


def _schemas():
    from core import registre
    return [s for s in registre.schemas_api(local_seulement=False) if s["name"] in OUTILS_DISTANTS]


def _executer(nom, arguments):
    """Un outil autorise, ou un refus. Jamais un N3, meme si la liste changeait."""
    from core import api_erreurs, registre
    outil = registre.get(nom)
    if (outil is None or nom not in OUTILS_DISTANTS or outil.confirmation or registre.est_n3(nom)
            or nom in registre.JAMAIS_A_DISTANCE):
        LOG.warning("telegram : outil refuse a distance : %s", nom)
        return "Cette action se fait au PC, pas à distance."
    try:
        return api_erreurs.humaniser(nom, registre.executer(outil, arguments or {}))
    except Exception as erreur:
        LOG.exception("telegram : outil %s", nom)
        return api_erreurs.pour_exception(nom, erreur)


def _route_sure(question):
    """Rappels et chiffres reels : memes routes fixes qu'a la voix."""
    from tools.api_en_ligne import router_api
    from tools.taches import router_rappel
    route = router_rappel(question) or router_api(question)
    return None if route is None else str(_executer(*route))


def repondre(question):
    """La reponse ecrite a un message."""
    from core import api_erreurs, registre
    from core.llm import llm
    direct = _route_sure(question)
    if direct is not None:
        return direct
    fournisseur = llm()
    if not fournisseur.disponible():
        return "Mon cerveau n'est pas disponible pour l'instant. Réessaie dans un moment."
    systeme = f"{CONSIGNE}\nNous sommes le {dt.datetime.now():%d/%m/%Y, %H:%M}."
    messages = list(_HISTORIQUE) + [{"role": "user", "content": question}]
    outils, donnees_recues = _schemas(), False
    for _ in range(TOURS_MAX):
        reponse = fournisseur.repondre(systeme, messages, outils)
        if getattr(reponse, "stop_reason", None) != "tool_use":
            texte = " ".join(b.text for b in reponse.content if getattr(b, "type", None) == "text").strip()
            texte = texte or "Je n'ai pas de réponse à ça."
            _HISTORIQUE.extend(({"role": "user", "content": question}, {"role": "assistant", "content": texte}))
            return texte
        messages.append({"role": "assistant", "content": reponse.content})
        resultats, echecs = [], []
        for bloc in reponse.content:
            if getattr(bloc, "type", None) != "tool_use":
                continue
            resultat = _executer(bloc.name, bloc.input)
            echecs.append(isinstance(resultat, api_erreurs.ReponseDirecte))
            if isinstance(resultat, api_erreurs.ReponseDirecte) and not donnees_recues and all(echecs):
                premier_echec = resultat
            contenu = str(resultat) if echecs[-1] else registre.baliser_externe(bloc.name, str(resultat))
            resultats.append({"type": "tool_result", "tool_use_id": bloc.id, "content": contenu})
        if echecs and all(echecs) and not donnees_recues:
            return premier_echec              # le modele ne peut pas improviser apres une panne
        donnees_recues = donnees_recues or not all(echecs)
        messages.append({"role": "user", "content": resultats})
    return "C'est trop long à traiter d'ici. Essaie plus simplement, ou au PC."


def _transcrire(client, vocal):
    if _ETAT["transcrire"] is None:
        return None, "Je ne peux pas écouter les vocaux pour l'instant, écris-moi plutôt."
    if vocal.get("duration", 0) > VOCAL_MAX_SECONDES or vocal.get("file_size", 0) > VOCAL_MAX_OCTETS:
        return None, "Ton vocal est trop long pour moi : deux minutes au maximum."
    fiche = _appeler(client, "getFile", file_id=vocal["file_id"])
    audio = client.get(f"{API}/file/bot{_jeton()}/{fiche['file_path']}", timeout=60)
    audio.raise_for_status()
    with tempfile.TemporaryDirectory() as dossier:
        chemin = Path(dossier) / "vocal.ogg"
        chemin.write_bytes(audio.content)
        texte = _ETAT["transcrire"](str(chemin))
    return (texte, None) if str(texte or "").strip() else (None, "Je n'ai rien entendu dans ton vocal.")


def _pour_moi(message):
    expediteur = (message.get("from") or {}).get("id")
    return expediteur == _utilisateur() and (message.get("chat") or {}).get("type") == "private"


def traiter(client, message):
    """Un message recu. Ne leve jamais : une erreur ne doit pas arreter l'ecoute."""
    if not _pour_moi(message):
        LOG.warning("telegram : message d'un autre compte ignore")
        return
    if time.time() - message.get("date", 0) > PERIME:
        envoyer(client, "J'étais éteint quand tu m'as écrit, je n'ai pas exécuté ce message. Renvoie-le si tu en as encore besoin.")
        return
    texte = str(message.get("text") or "").strip()
    if texte.lower() in ("/start", "/aide", "/help"):
        envoyer(client, AIDE, reply_markup=CLAVIER)
        return
    bouton = BOUTONS.get(RACCOURCIS.get(texte.lower(), texte))
    if bouton:
        _appeler(client, "sendChatAction", chat_id=_utilisateur(), action="typing")
        envoyer(client, str(_executer(*bouton)))
        return
    if texte.lower() == "/oubli":
        _HISTORIQUE.clear()
        envoyer(client, "C'est oublié.")
        return
    _appeler(client, "sendChatAction", chat_id=_utilisateur(), action="typing")
    if message.get("voice"):
        texte, probleme = _transcrire(client, message["voice"])
        if probleme:
            envoyer(client, probleme)
            return
    if not texte:
        envoyer(client, "Je ne sais lire que le texte et les vocaux pour l'instant.")
        return
    reponse = repondre(texte)
    envoyer(client, reponse)
    if message.get("voice") and bool(reglage("telegram.reponse_vocale", True)):
        _appeler(client, "sendChatAction", chat_id=_utilisateur(), action="record_voice")
        envoyer_vocal(client, reponse)


def presenter(client):
    """Menu des commandes et description du bot : gratuit, sans Telegram Premium."""
    for methode, donnees in (("setMyCommands", {"commands": COMMANDES}), ("setMyDescription", {"description": PRESENTATION}),
                             ("setMyShortDescription", {"short_description": "Ton assistant personnel, sur ton téléphone."}),
                             ("setChatMenuButton", {"menu_button": {"type": "commands"}})):
        try:
            _appeler(client, methode, **donnees)
        except (httpx.HTTPError, ValueError) as erreur:
            LOG.warning("telegram : %s impossible (%s)", methode, type(erreur).__name__)


def _ecouter():
    """Boucle d'ecoute. Une coupure reseau attend et reprend ; un jeton refuse arrete tout."""
    pause, position = 2, None
    with httpx.Client(trust_env=False) as client:
        try:
            presenter(client)
        except PermissionError:
            LOG.error("telegram : jeton refuse, ecoute arretee (voir telegram.token dans config.yaml)")
            return
        while not _ETAT["arret"].is_set():
            try:
                messages = _appeler(client, "getUpdates", delai=ATTENTE + 15, timeout=ATTENTE, offset=position,
                                    allowed_updates=["message"]) or []
                pause = 2
                for evenement in messages:
                    position = evenement["update_id"] + 1
                    if "message" in evenement:
                        try:
                            traiter(client, evenement["message"])
                        except Exception as erreur:
                            LOG.warning("telegram : message non traite (%s)", type(erreur).__name__)
                            try:
                                envoyer(client, "Je n'ai pas réussi à traiter ça. Réessaie dans un moment.")
                            except (httpx.HTTPError, PermissionError):
                                pass
            except PermissionError:
                LOG.error("telegram : jeton refuse, ecoute arretee (voir telegram.token dans config.yaml)")
                return
            except (httpx.HTTPError, ValueError) as erreur:
                LOG.warning("telegram : ecoute interrompue (%s), nouvel essai dans %d s", type(erreur).__name__, pause)
                _ETAT["arret"].wait(pause)
                pause = min(pause * 2, 60)


def demarrer(transcrire=None):
    """Lance l'ecoute si le bot est configure. Faux sinon."""
    if not configure() or (_ETAT["thread"] and _ETAT["thread"].is_alive()):
        return False
    _journal_sans_jeton()
    _ETAT.update(transcrire=transcrire)
    _ETAT["arret"].clear()
    _ETAT["thread"] = threading.Thread(target=_ecouter, name="telegram", daemon=True)
    _ETAT["thread"].start()
    LOG.info("telegram : ecoute active")
    return True


def arreter():
    _ETAT["arret"].set()
