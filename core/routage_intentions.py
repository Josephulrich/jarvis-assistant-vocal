"""Décision commune des routes prioritaires et des domaines d'outils.

Ce module ne réalise aucune action : il choisit seulement le chemin. Le micro
principal et les satellites consomment ainsi exactement la même décision, sans
dupliquer les heuristiques Alexa/média/Astra/Hermes.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import logging
import re

from core.modules import actif as modules_actif
from core.util import sans_accents

LOG = logging.getLogger("jarvis.routage_intentions")


@dataclass(frozen=True)
class Decision:
    """Route prioritaire à exécuter avant le LLM général."""

    type: str                         # "outil" | "vision" | "astra" | "hermes"
    outil: str = ""
    arguments: dict = field(default_factory=dict)
    tache: str = ""



_PREFIXES_CONVERSATIONNELS = (
    # interjections : « Non, mets-moi… », « Bon, lance… » ne cachent plus la demande
    "non non ", "non ", "oui ", "si ", "ok ", "okay ", "bon ", "alors ", "euh ", "heu ", "ah ",
    "bah ", "ben ", "en fait ", "plutot ", "attends ", "pardon ", "dis moi ", "dis ", "jarvis ",
    "hey jarvis ", "allez ", "vas y ",
    "est ce que tu pourrais me ", "est ce que tu pourrais nous ", "est ce que tu pourrais ",
    "est ce que tu peux me ", "est ce que tu peux nous ", "est ce que tu peux ",
    "est ce qu on pourrait ", "est ce qu on peut ",
    "tu pourrais me ", "tu pourrais nous ", "tu pourrais ",
    "pourrais tu me ", "pourrais tu nous ", "pourrais tu ",
    "tu peux me ", "tu peux nous ", "tu peux ",
    "peux tu me ", "peux tu nous ", "peux tu ",
    "je veux bien que tu ", "je veux que tu ", "je veux bien ", "je veux ",
    "je voudrais bien que tu ", "je voudrais que tu ", "je voudrais bien ", "je voudrais ",
    "j aimerais bien que tu ", "j aimerais que tu ", "j aimerais bien ", "j aimerais ",
    "j ai bien envie de ", "j ai bien envie d ", "j ai envie de ", "j ai envie d ",
    "je souhaite que tu ", "je souhaite ",
    "fais moi ", "fais nous ",
    "on pourrait s ", "on pourrait se ", "on pourrait ",
    "on peut s ", "on peut se ", "on peut ",
    "on va s ", "on va se ", "on va ",
    "dis jarvis ", "dis moi jarvis ", "dis moi ",
    "hey jarvis ", "salut jarvis ", "jarvis ",
    "vas y ", "allez ",
)

_SUFFIXES_CONVERSATIONNELS = (
    " s il te plait", " s il vous plait", " stp", " svp", " merci jarvis", " merci",
    " maintenant", " aujourd hui", " pour moi",
)

_CONJUGUAISONS_VERS_IMPERATIF = {
    "lancer": "lance", "lances": "lance",
    "ouvrir": "ouvre", "ouvres": "ouvre",
    "chercher": "cherche", "cherches": "cherche",
    "rechercher": "cherche", "recherches": "cherche",
    "trouver": "trouve", "trouves": "trouve",
    "retrouver": "trouve", "retrouves": "trouve",
    "ajouter": "ajoute", "ajoutes": "ajoute",
    "rajouter": "ajoute", "rajoutes": "ajoute",
    "noter": "note", "notes": "note",
    "generer": "genere", "generes": "genere",
    "dessiner": "dessine", "dessines": "dessine",
    "creer": "cree", "crees": "cree",
    "afficher": "affiche", "affiches": "affiche",
    "montrer": "montre", "montres": "montre",
    "mettre": "mets", "mettes": "mets",
    "jouer": "joue", "joues": "joue",
    "ecouter": "ecoute", "ecoutes": "ecoute",
    "regarder": "regarde", "regardes": "regarde",
    "resumer": "resume", "resumes": "resume",
    "lire": "lis", "lises": "lis",
    "fermer": "ferme", "fermes": "ferme",
    "arreter": "arrete", "arretes": "arrete",
    "couper": "coupe", "coupes": "coupe",
    "supprimer": "supprime", "supprimes": "supprime",
}


def epurer_phrase_naturelle(phrase: str) -> str:
    """Transforme une formulation de conversation en commande directe équivalente."""
    if not phrase:
        return ""
    p = " ".join(re.sub(r"[^a-z0-9]+", " ", sans_accents(str(phrase).lower())).split())
    change = True
    while change and p:
        change = False
        for pref in _PREFIXES_CONVERSATIONNELS:
            if p.startswith(pref):
                p = p[len(pref):].strip()
                change = True
                break
        for suff in _SUFFIXES_CONVERSATIONNELS:
            if p.endswith(suff):
                p = p[:-len(suff)].strip()
                change = True
                break
    mots = p.split()
    while mots and mots[0] in {"m", "me", "moi", "nous", "te", "toi", "se", "s", "donc", "bien"}:
        mots.pop(0)
    if mots and mots[0] in _CONJUGUAISONS_VERS_IMPERATIF:
        mots[0] = _CONJUGUAISONS_VERS_IMPERATIF[mots[0]]
    return " ".join(mots)

def decider_prioritaire(phrase: str, piece: str = "") -> Decision | None:
    """Renvoie une route déterministe commune au PC et aux satellites."""
    phrase = str(phrase or "").strip()
    if not phrase:
        return None

    # Caméra/gestes : commandes locales explicites, avant toute interprétation
    # domotique ou média.
    try:
        from tools.gestes import (demande_calibration_gestes,
                                  demande_demo_gestes,
                                  demande_mode_regard,
                                  demande_mode_visio)
        regard = demande_mode_regard(phrase)
        visio = demande_mode_visio(phrase)
        if regard is True:
            return Decision("outil", "lancer_mode_regard")
        if regard is False:
            return Decision("outil", "quitter_mode_regard")
        if visio is True:
            return Decision("outil", "lancer_demo_gestes")
        if visio is False:
            return Decision("outil", "controler_gestes", {"actif": False})
        if demande_demo_gestes(phrase):
            return Decision("outil", "lancer_demo_gestes")
        if demande_calibration_gestes(phrase):
            return Decision("outil", "lancer_calibration_gestes")
    except Exception:
        LOG.exception("routage caméra et gestes")

    # Une invocation Astra explicite choisit l'outil sans passer par le LLM ;
    # elle ne vaut PAS autorisation : controle_pc_astra (N3) reste confirmé au
    # PC, et il est refusé depuis un satellite.
    try:
        from tools.astra_pc import extraire_commande_explicite
        tache = extraire_commande_explicite(phrase)
        if tache is not None:
            return Decision("astra", tache=tache)
    except Exception:
        LOG.exception("routage Astra explicite")

    # « recommence », « refais-le », « reessaie » : la derniere tache de travail, jamais
    # la touche Lecture/Pause. Sans tache ni musique en cours, le modele decide (il a
    # la tache en contexte), aucune regle a mots-cles ne s'en saisit.
    try:
        from core import tache
        refaire = tache.reprise(phrase) or tache.suite(phrase)
        if refaire:
            return Decision("outil", refaire[0], refaire[1])
        if tache.est_reprise(phrase) and (tache.derniere() or not _lecture_en_cours()):
            return None
    except Exception:
        LOG.exception("routage reprise de tache")

    if est_demande_vision_ecran(phrase):
        return Decision("vision", tache=phrase)

    phrase_epuree = epurer_phrase_naturelle(phrase)
    phrases_a_tester = [phrase]
    if phrase_epuree and phrase_epuree != phrase:
        phrases_a_tester.append(phrase_epuree)

    for p in phrases_a_tester:
        for module, fonction in (
            ("tools.identite", "router_identite"),     # « qui t'a cree ? » : jamais le LLM
            ("tools.taches", "router_rappel"),         # « rappelle-moi... » prime sur son contenu
            ("tools.brief", "router_bilan"),           # « le bilan de ma journee »
            ("tools.api_en_ligne", "router_api"),      # Tempo, change, F1 : donnees reelles, jamais de tete
            ("tools.diagnostic", "router_diagnostic"),  # « etat des systemes ? » : instantane
            ("tools.lecteur", "router_playlist_locale"),  # « joue ma playlist Travail » (locale)
            ("tools.spotify", "router_creation_playlist"),  # « crée une playlist » : avant le LLM
            ("tools.schema_electronique", "router_schema"),   # avant images et CAO (« dessine... »)
            ("tools.mail", "router_mail"),
            ("tools.agenda", "router_agenda"),
            ("tools.images", "router_image"),
            ("tools.cad", "router_conception"),
            ("tools.taches", "router_taches"),
            ("tools.recherche", "router_recherche"),
            ("tools.web", "router_recherche_web"),
            ("tools.fichiers", "router_fichiers"),
            ("tools.quotidien", "router_quotidien"),
            ("tools.alexa", "router_commande"),
            ("tools.media", "router_commande_media"),
            ("tools.apps", "router_ouverture_simple"),
            ("tools.colis", "router_suivi"),
        ):
            if not modules_actif(module.rsplit(".", 1)[-1]):
                continue
            try:
                mod = __import__(module, fromlist=[fonction])
                route = getattr(mod, fonction)(p, piece=piece)
                if route:
                    nom, arguments = route
                    return Decision("outil", nom, arguments or {})
            except Exception:
                LOG.exception("routage prioritaire %s", module)

    try:
        from tools.deleguer_a_hermes import extraire_tache_contenu
        tache = extraire_tache_contenu(phrase)
        if tache is not None:
            return Decision("hermes", tache=tache)
    except Exception:
        LOG.exception("routage Hermes contenu")

    return None


def _lecture_en_cours():
    """Le lecteur de Jarvis joue (ou est en pause) : « reprends » vise alors la musique."""
    try:
        from tools import lecteur
        return lecteur.etat() is not None
    except Exception:
        return False


_REFERENCES_ECRAN = (
    "ecran", "affiche", "cette erreur", "ce message", "cette fenetre",
    "cette page", "ce texte", "ce qui est ouvert", "ce que tu vois",
)
_INTENTIONS_VISION = (
    "lis", "lire", "regarde", "voir", "decris", "decrire", "explique",
    "expliquer", "traduis", "traduire", "c est quoi", "qu est ce que",
    "que vois tu", "qu est ce qui", "qu est ce qu il y a", "il y a quoi", "y a quoi",
    "tu vois quoi", "analyse", "resume",
)
# Questions courtes sur « ici », posees devant le PC : elles visent l'ecran.
_QUESTIONS_ICI = (
    "qu est ce qu il y a ici", "qu est ce que c est ici", "c est quoi ici", "il y a quoi ici",
    "y a quoi ici", "tu vois quoi", "qu est ce que tu vois", "que vois tu", "dis moi ce que tu vois",
)
_ACTIONS_ECRAN = (
    "clique", "double clique", "tape ", "saisis", "ouvre", "ferme", "deplace",
    "active", "desactive", "selectionne", "configure", "installe", "supprime",
)


def est_demande_vision_ecran(phrase: str) -> bool:
    """Vrai pour une lecture visuelle sans action sur l'interface."""
    p = " ".join(re.sub(
        r"[^a-z0-9]+", " ", sans_accents(str(phrase or "").lower())
    ).split())
    if any(action in p for action in _ACTIONS_ECRAN):
        return False
    if any(m in p for m in ("webcam", "camera", "je tiens", "dans ma main")):
        return False                     # la camera a son propre outil
    if any(p == q or p.startswith(q + " ") for q in _QUESTIONS_ICI) and len(p.split()) <= 9:
        return True
    return (any(ref in p for ref in _REFERENCES_ECRAN)
            and any(intent in p for intent in _INTENTIONS_VISION))


# Groupes utilisés uniquement pour réduire le catalogue d'outils transmis au
# LLM. Une action inconnue conserve le catalogue complet : le filtrage améliore
# les cas clairs sans rendre les formulations nouvelles impossibles.
_DOMAINES = (
    (("modelise", "modeliser", "modelisation", " cao ", "cadquery", "concois", "concevoir",
      "piece mecanique", "une piece", "la piece", "fichier step", " step ", " stl ",
      "equerre", "support en l", "apercu 3d"),
     {"cad"}),
    ((" image", "illustration", " photo de ", " dessin", " genere "),
     {"images"}),

    ((" schema", "circuit", "resistance", "condensateur", "transistor", "mosfet", "igbt",
      "bipolaire", "diode", "transfo", "redress", "ampli op", "diviseur de tension", "pull up",
      "decouplage", "electronique"),
     {"schema_electronique"}),
    ((" recette", " cuisine", " cuisiner", " manger", " acheter", " prix", " pas cher", "restaurant",
      " resto", "boulangerie", "pharmacie", "magasin", " je suis a ", " je suis en ", " rayon",
      "compare", "shopping", "courses"),
     {"quotidien", "web"}),
    ((" trouve", " retrouve", " cherche", " ou est ", " ou sont ", "datasheet", " cv ",
      "fiche technique", "index"),
     {"recherche", "fichiers", "web"}),
    ((" pdf ", " word ", " docx ", "document", "fichier", "resume", " lis ", "lire le",
      " mp3", " mp4", " mkv", " wav", " flac", "photo", "image", "mes telechargements",
      "mes documents", "mon dossier", "mes videos", "ma musique", "du bureau"),
     {"fichiers", "lecteur", "systeme"}),
    (("heure", "date", "minuteur", "chronometre", "alarme", "rappel"),
     {"temps", "notes"}),
    (("concentration", "mode focus", "pomodoro"), {"mode_focus", "lecteur", "temps"}),
    (("client", "heures", "facturation", "chrono de travail", "suivi du temps"),
     {"time_tracker", "temps"}),
    (("cours", "interroge", "questions de revision", "questions sur ce chapitre"),
     {"etude", "fichiers"}),
    (("meteo", "temperature", "pleut", "pluie", "temps fait"), {"meteo"}),
    (("hier", "recemment", "dernierement", "actualite", "actuel",
      "en ce moment", "qui a gagne", "vainqueur", "resultat du",
      "ballon d or", "qui est", "qui sont", "c est quoi", "qu est ce",
      "quel est", "quelle est", "quels sont", "quelles sont",
      "combien de", "combien coute", "combien vaut", "date de sortie",
      "quand sort", "quand est", "ou se trouve", "dernier film",
      "derniere version", "dernier modele", "prix de", "cherche sur le web",
      "cherche sur internet", "cherche en ligne", "cherche des infos"), {"web"}),
    (("mail", "mails", "email", "emails", "courriel", "courriels", "gmail",
      "messagerie", "boite de reception"),
     {"mail", "factures", "brief"}),
    (("colis", "paquet", "livraison", "livraisons", "mes commandes", "ma commande"),
     {"colis", "mail"}),
    (("agenda", "calendrier", "rendez vous", "evenement", "deadline", "reunion",
      "reunions", "planning"),
     {"agenda", "loopstr", "suivi"}),
    (("spotify", "playlist", "musique", "chanson", "morceau", "netflix",
      "volume", "pause", "lecture", "piste", "sortie audio", " joue ", " ecoute ",
      "youtube", "album", "opening", "ending", "generique", "clip", " ost ",
      "video", "soundtrack"),
     {"spotify", "media", "musique", "audio", "systeme", "lecteur"}),
    (("lumiere", "lampe", "hue", "amaran", "clim", "climatisation",
      "ventilateur", "prise", "alexa", "echo", "domotique"),
     {"lumieres", "amaran", "alexa", "google_home", "modes", "scenes"}),
    (("mode visio", "mode vision", "controle gestuel", "controle par gestes",
      "gestes visibles", "regarde mes mains", "webcam"), {"gestes"}),
    (("ecran", "fenetre", "souris", "clique", "clic", "ordinateur", " pc ",
      "application", "logiciel", "dossier", "telechargements", "parametre"),
     {"ecran", "souris", "apps", "systeme", "astra_pc", "gestes", "stats"}),
    (("brave", "chrome", "navigateur", "onglet", "site", "page web", "internet",
      "cherche sur le web", "recherche web", "reserve", "reservation"),
     {"navigateur", "web", "reservation"}),
    (("script python", "programme python", "code python", "automatise", "automatisation",
      "execute le code", "execute un script", "lance un script", "en arriere plan"),
     {"script_runner"}),
    (("script", "hook", "accroche", "storyboard", "contenu", "video",
      "youtube", "tiktok", "reel", "publication", "inspiration"),
     {"contenu", "suivi", "deleguer_a_hermes"}),
    (("hermes", "recherche de fond", "analyse approfondie", "compare",
      "comparaison", "synthese", "veille"), {"deleguer_a_hermes", "web"}),
    (("discord", "mention", "salon discord"), {"discord_bot"}),
    (("instagram", "abonne", "followers", "vues"), {"instagram"}),
    (("appel", "appelle", "telephone", "raccroche"), {"appels", "appel_direct"}),
    (("obs", "stream", "direct", "replay", "scene", "enregistrement"), {"obs", "scenes"}),
    (("memoire", "souviens", "rappelle toi", "oublie"), {"memoire"}),
    (("note", "notes", "idee", "pense bete", " tache", "taches", "todo", "liste de", "a faire",
      "rappelle moi", "rappel", "j ai fini", "coche"), {"notes", "taches", "rappels"}),
    (("mode hybride", "mode qualite", "mode local", "mode cloud"),
     {"budget", "modes"}),
    (("budget", "cout", "depense", "consommation api"), {"budget"}),
    (("abonnement", "transaction", "releve", "finance"), {"finances", "factures"}),
    (("gpu", "cpu", "ram", "memoire vive", "statistiques pc"), {"stats"}),
    (("diagnostic", "systemes", "check-up", "checkup", "tout fonctionne"), {"diagnostic", "stats"}),
    (("camera", "webcam", "je tiens", "je te montre", "regarde ca", "regarde ce que",
      "tu vois ce", "tu vois ma", "tu vois mon", "ce composant", "cette piece",
      "cette etiquette", "cette carte"), {"camera"}),
    (("simule", "simulation", "trace la courbe", "trace le graphique", "graphique", "courbe",
      "resous", "equation", "modelise", "atelier", "script", "analyse les donnees"),
     {"atelier", "calcul"}),
    (("projet", "ou en est", "ou on en est", "on part sur", "il reste quoi", "etape"),
     {"projets"}),
    (("souviens", "rappelle moi", "la derniere fois", "on avait dit", "je t avais dit",
      "on a parle", "on en a parle", "nos conversations"), {"souvenirs", "projets", "memoire"}),
    ((" calcul", "combien fait", "combien font", "convertis", "conversion", " racine ",
      "pourcentage", " volt", " amper", " watt", " ohm", " kw", " kwh", " newton", " pascal",
      " joule", " section ", "dimensionn", "chute de tension", "resistance", "puissance", "diviseur",
      " couple ", " pression ", " debit ", " vitesse ", " masse ", " densite ",
      " mm ", " cm ", " km h ", " pouce", " degres "), {"calcul"}),
    (("personnalite", "mode neutre", "mode concis", "sarcastique"),
     {"personnalite", "modes"}),
    (("presence", "je suis rentre", "je pars", "retour maison"),
     {"presence", "scenes"}),
)

_VERBES_ACTION_GENERIQUES = {
    "active", "activer", "affiche", "afficher", "ajoute", "ajouter",
    "baisse", "baisser", "change",
    "changer", "controle", "controler", "corrige", "corriger", "cree", "creer",
    "demarre", "demarrer", "envoie", "envoyer", "eteins", "eteindre", "ferme",
    "fermer", "fais", "faire", "lance", "lancer", "lis", "lire", "mets",
    "mettre", "modifie", "modifier", "montre", "montrer", "note", "noter",
    "ouvre", "ouvrir", "planifie", "planifier", "prepare", "preparer",
    "programme", "programmer", "cherche", "chercher", "supprime", "supprimer",
    "suivre", "verifie", "verifier", "trouve", "trouver",
}
_MARQUES_DEMANDE = (
    "je veux", "je voudrais", "j aimerais", "tu peux", "peux tu", "tu pourrais",
    "pourrais tu", "est ce que tu peux", "est ce que tu pourrais", "est ce qu on peut",
    "est ce qu on pourrait", "on peut", "on pourrait", "j ai envie", "fais moi", "fais nous",
    "peux tu me", "tu peux me", "tu pourrais me", "pourrais tu me", "je souhaite",
    "j aimerais bien", "je voudrais bien", "je veux bien", "pourriez vous", "pouvez vous",
)


def modules_pour_phrase(phrase: str) -> set[str] | None:
    """Modules utiles au LLM, ensemble vide pour une réponse sans outil.

    ``None`` signifie « catalogue complet » : repli conservateur lorsqu'une action
    est demandée mais que son domaine n'est pas reconnu.
    """
    normalise = " ".join(re.sub(
        r"[^a-z0-9]+", " ", sans_accents(str(phrase or "").lower())
    ).split())
    enveloppe = f" {normalise} "
    modules = set()
    for expressions, candidats in _DOMAINES:
        if any(expr in enveloppe for expr in expressions):
            modules.update(candidats)
    if modules:
        # Ces outils transverses sont petits et fréquemment nécessaires après une
        # action spécialisée (réponse, changement de mode, état des tâches).
        modules.update({"reponses", "atelier", "api_en_ligne"})
        return modules

    mots = set(normalise.split())
    if mots & _VERBES_ACTION_GENERIQUES:
        return None
    # « je veux… », « tu peux… » annoncent une demande : mieux vaut tout le catalogue
    # qu'une reponse sans outil qui improvise.
    if any(f" {marque} " in enveloppe for marque in _MARQUES_DEMANDE):
        return None
    # Questions informatives (qui, quoi, pourquoi, quand, comment, est-ce que...) hors conversation polie
    _MQ = ("qui", "quoi", "pourquoi", "quand", "comment", "combien", "quel", "quelle", "quels", "quelles", "est ce que", "sais tu")
    if "?" in str(phrase or "") or any(f" {mq} " in enveloppe or normalise.startswith(f"{mq} ") for mq in _MQ):
        if "comment ca va" not in normalise and "comment vas tu" not in normalise and "ca va" not in normalise:
            # L'atelier pour ce qu'aucun outil ne sait faire, les services en ligne pour le reste.
            return {"web", "reponses", "atelier", "api_en_ligne"}
    return set()
