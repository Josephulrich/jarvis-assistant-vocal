"""Tache en cours : la derniere vraie tache de travail (schema, piece 3D, image, playlist,
calcul...) et son resultat.

Sans elle, « recommence », « refais-le » ou « reessaie » n'ont pas d'objet : une regle a
mots-cles les prenait pour « reprends la lecture » et appuyait sur Lecture/Pause. Ici :
  - chaque outil de travail execute est memorise (nom, arguments, succes ou echec) ;
  - « recommence » (seul, ou avec « le schema », « la piece »...) relance cette tache ;
  - le modele recoit la tache en cours dans son contexte, pour comprendre les suites
    (« change R2 », « plus grand », « et en 12 V ? »).
Rien n'est ecrit sur le disque : c'est la memoire de travail de la session.
"""
import re
import threading
import time

from core.util import sans_accents

DUREE = 45 * 60                      # au-dela, « recommence » ne vise plus cette tache

# Familles d'outils de travail, et les mots qui les designent dans une phrase.
FAMILLES = {
    "schema": ({"dessiner_schema", "modifier_schema"}, ("schema", "circuit", "montage")),
    "cao": ({"concevoir_piece", "modifier_piece", "afficher_fichier_3d"},
            ("piece", "modele", "cao", "3d", "maquette", "conception", "verin", "vis")),
    "image": ({"generer_image"}, ("image", "illustration", "dessin", "photo")),
    "playlist": ({"creer_playlist"}, ("playlist",)),
    "calcul": ({"calculer", "calculer_pont_diviseur"}, ("calcul", "pont", "diviseur")),
    "recherche": ({"chercher_web", "chercher_fichier", "consulter_documentation"},
                  ("recherche", "cherche")),
    "script": ({"executer_script_python", "lancer_atelier"}, ("script", "simulation", "code")),
    "musique": ({"lire_musique", "lire_spotify", "lire_playlist_locale"},
                ("musique", "son", "opening", "ending", "chanson", "morceau", "titre", "generique")),
}
_OUTIL_FAMILLE = {nom: f for f, (noms, _mots) in FAMILLES.items() for nom in noms}

_VERBES_REPRISE = (
    "recommence", "recommencer", "refais", "refaire", "reessaie", "reessaye", "reessayer",
    "retente", "retenter", "relance", "relancer", "reprends", "reprendre", "rebelote",
    "encore une fois", "une nouvelle fois", "fais le encore", "fais la encore", "redo",
    "essaie encore", "essaye encore", "essaie a nouveau", "essaye a nouveau",
)
_ECHEC = re.compile(r"\b(?:echec|echoue|pas reussi|impossible|erreur|ne repond pas|introuvable)\b")

_VERROU = threading.Lock()
_TACHES = {}                         # famille -> derniere tache de cette famille
_DERNIERE = {"famille": None}


def _normaliser(texte):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", sans_accents(str(texte or "").lower())).split())


def memoriser(nom_outil, arguments, resultat):
    """Appele apres chaque outil : garde les seuls outils de travail."""
    famille = _OUTIL_FAMILLE.get(nom_outil)
    if famille is None:
        return
    texte = resultat if isinstance(resultat, str) else str(
        (resultat or {}).get("apercu", "") if isinstance(resultat, dict) else resultat)
    with _VERROU:
        _TACHES[famille] = {"outil": nom_outil, "arguments": dict(arguments or {}),
                            "resultat": texte[:400], "echec": bool(_ECHEC.search(_normaliser(texte[:300]))),
                            "t": time.time(), "famille": famille}
        _DERNIERE["famille"] = famille


def derniere(famille=None, maintenant=None):
    """Derniere tache (d'une famille, ou toutes familles), si elle est recente."""
    maintenant = maintenant or time.time()
    with _VERROU:
        tache = _TACHES.get(famille or _DERNIERE["famille"] or "")
    if tache and maintenant - tache["t"] <= DUREE:
        return dict(tache)
    return None


def est_reprise(phrase):
    """Vrai si la phrase demande de refaire quelque chose (« recommence », « refais-le »)."""
    p = f" {_normaliser(phrase)} "
    return any(f" {v} " in p for v in _VERBES_REPRISE)


def reprise(phrase):
    """(outil, arguments) a relancer pour « recommence [le schema] », sinon None.

    Avec un objet nomme (« recommence le schema »), la derniere tache de cette famille ;
    sans objet (« recommence », « refais-le »), la derniere tache tout court. Une phrase
    qui apporte une vraie consigne (« refais-le en 12 V ») revient au modele, qui a la
    tache en contexte pour l'adapter."""
    if not est_reprise(phrase):
        return None
    mots = _normaliser(phrase).split()
    famille = next((f for f, (_n, designations) in FAMILLES.items()
                    if any(d in mots for d in designations)), None)
    tache = derniere(famille)
    if tache is None:
        return None
    vides = {"le", "la", "les", "l", "ca", "moi", "s", "il", "te", "plait", "stp", "jarvis",
             "encore", "une", "fois", "nouvelle", "a", "nouveau", "un", "peu", "vas", "y",
             "allez", "ok", "bon", "alors", "et", "de", "du", "fais", "essaie", "essaye"}
    designations = set(FAMILLES[tache["famille"]][1])
    reste = [m for m in mots if m not in vides and m not in designations
             and not any(m == v or v.startswith(m + " ") or v.endswith(" " + m) for v in _VERBES_REPRISE)]
    if reste:
        return None                      # « refais-le en 12 V » : au modele d'adapter
    return tache["outil"], tache["arguments"]


_SUITES = re.compile(
    r"^(?:et )?(?:la )?(?:meme|meme chose|pareil|idem|la meme|le meme)(?: chose)?"
    r"(?: (?:de|d|du|des|pour|avec|mais avec|mais pour|en))? (.+)$"
    r"|^et (?:de|d|du|des|pour|avec) (.+)$|^maintenant (?:de|d|du|des|celui de|celle de) (.+)$")


def est_suite(phrase):
    """« meme de Tokyo Revengers », « pareil pour Naruto », « et de One Piece »."""
    return bool(_SUITES.match(_normaliser(phrase)))


def suite(phrase):
    """(outil, arguments) : la derniere tache refaite avec un nouvel objet, si elle s'y
    prete (une recherche musicale « opening 1 de Naruto » -> « opening 1 de Tokyo
    Revengers »). Les autres suites reviennent au modele, qui a la tache en contexte."""
    m = _SUITES.match(_normaliser(phrase))
    tache = derniere()
    if not m or tache is None or tache["famille"] != "musique":
        return None
    objet = next(g for g in m.groups() if g)
    if len(objet.split()) > 8:
        return None
    arguments = dict(tache["arguments"])
    ancienne = str(arguments.get("recherche") or "")
    tete = re.match(r"^(.*\b(?:de|d|du|des)) ", ancienne)
    arguments["recherche"] = f"{tete.group(1)} {objet}" if tete else objet
    return tache["outil"], arguments


def contexte():
    """Ligne de contexte pour le modele : la tache en cours, son etat et quoi en faire."""
    tache = derniere()
    if tache is None:
        return ""
    etat = "a ECHOUE" if tache["echec"] else "a reussi"
    return (f"\n\nTACHE EN COURS (il y a {int((time.time() - tache['t']) // 60)} min) : "
            f"{tache['outil']}({_court(tache['arguments'])}) {etat} ; resultat : "
            f"« {tache['resultat'][:220]} ». Les demandes de suite (« recommence », "
            "« modifie-le », « change… », « plus grand », « et si… ») portent sur cette "
            "tache : reutilise ses arguments en les adaptant.")


def _court(arguments):
    return ", ".join(f"{k}={str(v)[:80]!r}" for k, v in list(arguments.items())[:4])


def oublier():
    with _VERROU:
        _TACHES.clear()
        _DERNIERE["famille"] = None
