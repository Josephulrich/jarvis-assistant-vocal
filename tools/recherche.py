"""Chercher un fichier sur le PC : « trouve ma datasheet STM32 », « ou est mon CV »,
« ouvre le fichier du moteur ».

Reflexe : toute demande de ressource cherche D'ABORD sur le PC (core/recherche_fichiers.py).
Plusieurs resultats -> liste numerotee (nom + emplacement), « ouvre le 2 » ; un seul ->
il est ouvert si on l'a demande, sinon son emplacement est donne. Rien -> « je n'ai pas
trouve ce fichier sur ton PC », et SEULEMENT alors Jarvis propose Internet (« oui » ->
chercher_web). Jamais d'invention : chaque fichier cite existe et est affiche dans la
console avec son chemin complet.
"""
import logging
import os
import re
import subprocess
import time
from pathlib import Path

from core import recherche_fichiers as rf
from core.registre import outil
from core.util import sans_accents
from tools.lecteur import console

LOG = logging.getLogger("jarvis.recherche")

_CHOIX = {"fichiers": [], "t": 0.0, "action": "trouver"}     # derniere liste proposee
_WEB = {"requete": "", "t": 0.0}                             # Internet propose apres un echec
DELAI_CHOIX = 300
DELAI_WEB = 120
EXT_3D = (".step", ".stp", ".iges", ".igs", ".brep", ".brp", ".stl", ".obj", ".ply", ".off")


def _recent(t, delai):
    return bool(t) and time.time() - t < delai


def _lieux(resultat):
    return ", ".join(d.name for d in resultat.lieux[:6]) + (
        f" et {len(resultat.lieux) - 6} autres" if len(resultat.lieux) > 6 else "")


def ouvrir(chemin, action="ouvrir"):
    """Ouvre un fichier selon son type, avec l'outil qui sait le faire."""
    from core import fichiers_locaux as fl
    chemin = Path(chemin)
    if not chemin.exists():
        return f"{chemin.name} n'existe plus a cet endroit."
    if chemin.is_dir():
        os.startfile(str(chemin))
        console(f"DOSSIER ouvert dans l'explorateur : {chemin}")
        return f"J'ai ouvert le dossier {chemin.name} dans l'explorateur."
    genre = fl.type_de(chemin)
    if chemin.suffix.lower() in EXT_3D or chemin.suffix.lower() in (".sldprt", ".sldasm"):
        from tools.cad import afficher_fichier_3d
        return afficher_fichier_3d(str(chemin))
    from tools import fichiers
    if genre in ("audio", "video"):
        return fichiers.jouer_fichier_media(str(chemin))
    if genre == "image":
        return fichiers.ouvrir_image(str(chemin))
    if genre in ("pdf", "word", "texte"):
        if action == "lire":
            return fichiers.lire_document(str(chemin))
        if action == "resumer":
            return fichiers.resumer_document(str(chemin))
        return fichiers.ouvrir_document(str(chemin))
    try:
        os.startfile(str(chemin))                    # application par defaut de Windows
    except OSError as e:
        console(f"ECHEC de l'ouverture de {chemin} : {e}")
        return f"Windows ne sait pas ouvrir {chemin.name} ({e})."
    console(f"ouvert avec l'application par defaut de Windows : {chemin}")
    return f"J'ai demande a Windows d'ouvrir {chemin.name} avec son application par defaut."


@outil(
    nom="chercher_fichier",
    description="CHERCHE UN FICHIER SUR LE PC de l'utilisateur, par nom et mots-cles, sans "
                "chemin : Documents, Telechargements, Bureau, Images, Videos, Musique, dossiers "
                "de projets. A appeler EN PREMIER pour toute ressource personnelle ('trouve ma "
                "datasheet STM32', 'ou est mon CV', 'ouvre le fichier du moteur', 'mon rapport "
                "de stage'), AVANT toute recherche web. action : trouver (donner l'emplacement), "
                "ouvrir, lire, resumer, jouer.",
    parametres={
        "type": "object",
        "properties": {
            "recherche": {"type": "string", "description": "Ce que l'utilisateur cherche, avec ses mots."},
            "action": {"type": "string", "enum": ["trouver", "ouvrir", "lire", "resumer", "jouer"],
                       "description": "Que faire du fichier trouve. trouver par defaut."},
        },
        "required": ["recherche"],
    },
    final=True,
    affichage="toujours",
)
def chercher_fichier(recherche: str = "", action: str = "trouver", **autres) -> str:
    recherche = str(recherche or next((v for v in autres.values() if isinstance(v, str)), "")).strip()
    action = action if action in ("trouver", "ouvrir", "lire", "resumer", "jouer") else "trouver"
    resultat = rf.chercher(recherche)
    cible = resultat.dossier_cible
    if not resultat.mots and cible is None:
        return "Dis-moi le nom ou des mots-cles du fichier a chercher."
    if not resultat.mots:                              # « que contient le dossier X »
        if not resultat.fichiers:
            return f"Le dossier {cible.name} ({rf.lisible(cible)}) ne contient aucun fichier."
        _CHOIX.update(fichiers=[f.chemin for f in resultat.fichiers], t=time.time(), action=action)
        console(f"CONTENU de {cible} (sous-dossiers compris) : {resultat.total} fichiers")
        for i, f in enumerate(resultat.fichiers, 1):
            console(f"  {i}. {f.chemin}")
        liste = " ; ".join(f"{i}, {f.chemin.name}" for i, f in enumerate(resultat.fichiers[:5], 1))
        return (f"Le dossier {cible.name} contient {resultat.total} fichiers, sous-dossiers "
                f"compris. Les plus recents : {liste}. Dis-moi lequel ouvrir, ou ce que tu y "
                "cherches.")
    mots = " ".join(resultat.mots)
    console(f"RECHERCHE sur le PC : « {mots} » ({resultat.source}, {resultat.duree:.1f} s, "
            f"{len(resultat.fichiers)} resultat(s))")
    lent = resultat.incomplet or resultat.duree > 3
    conseil_index = (" La recherche a ete coupee faute de temps : dis « construis l'index des "
                     "fichiers » pour que je fouille tout, et plus vite." if resultat.incomplet else
                     " Elle a ete lente : dis « construis l'index des fichiers » pour l'accelerer."
                     if lent and resultat.source != "index" else "")
    if not resultat.fichiers:
        _CHOIX.update(fichiers=[], t=0.0)
        _WEB.update(requete=recherche, t=time.time())
        ou = (f"le dossier {cible.name} et ses sous-dossiers" if cible is not None
              else _lieux(resultat) + ", sous-dossiers compris")
        console(f"RIEN TROUVE sur le PC pour « {mots} » (fouille : {ou})")
        return (f"Je n'ai pas trouve ce fichier sur ton PC : rien ne correspond a « {mots} » "
                f"dans {ou}.{conseil_index} Veux-tu que je cherche sur Internet ?")
    _WEB.update(requete="", t=0.0)
    fichiers = resultat.fichiers
    # Precision honnete : aucun fichier n'a TOUS les mots, ou seulement des dossiers.
    partiel = rf.mots_trouves(fichiers[0].score) < len(resultat.mots)
    precision = (" Seulement des dossiers correspondent, aucun fichier." if resultat.seulement_dossiers
                 else " Aucun fichier ne contient tous tes mots ; voici les plus proches." if partiel
                 else "")
    dans = f" dans le dossier {cible.name}" if cible is not None else ""
    for i, f in enumerate(fichiers, 1):
        console(f"  {i}. {f.chemin}" + ("  [dossier]" if f.dossier else ""))
    _CHOIX.update(fichiers=[f.chemin for f in fichiers], t=time.time(), action=action)
    if len(fichiers) == 1:
        seul = fichiers[0]
        if action != "trouver":
            return ouvrir(seul.chemin, "lire" if action == "lire" else
                          "resumer" if action == "resumer" else "ouvrir")
        quoi = "le dossier" if seul.dossier else ""
        return (f"Je l'ai trouve{dans} : {quoi} {seul.chemin.name}, dans {seul.emplacement}."
                f"{precision} Je l'ouvre ?{conseil_index}").replace("  ", " ")
    liste = " ; ".join(f"{i}, {f.chemin.name}{' (dossier)' if f.dossier else ''}, dans "
                       f"{f.emplacement}" for i, f in enumerate(fichiers[:5], 1))
    plus = f" Et {len(fichiers) - 5} autres, affiches dans la console." if len(fichiers) > 5 else ""
    total = max(resultat.total, len(fichiers))
    nombre = (f"{total} fichiers, voici les {len(fichiers)} meilleurs" if total > len(fichiers)
              else f"{len(fichiers)} fichiers")
    if total > len(fichiers):
        plus += " Precise un mot si ce n'est pas dans la liste."
    return (f"J'ai trouve {nombre} pour « {mots} »{dans} :{precision} {liste}.{plus} "
            f"Lequel j'ouvre ? Dis par exemple « le premier ».{conseil_index}")


@outil(
    nom="ouvrir_resultat",
    description="Ouvre (ou montre dans l'explorateur) un fichier de la DERNIERE liste "
                "proposee par chercher_fichier. Pour 'ouvre le 2', 'le premier', 'ouvre-le', "
                "'montre-le dans l'explorateur'.",
    parametres={
        "type": "object",
        "properties": {
            "numero": {"type": "integer", "description": "Numero dans la liste (1 = premier)."},
            "explorateur": {"type": "boolean",
                            "description": "true = montrer le fichier dans l'explorateur Windows."},
        },
    },
    final=True,
)
def ouvrir_resultat(numero: int = 1, explorateur: bool = False, **autres) -> str:
    fichiers = _CHOIX["fichiers"]
    if not fichiers or not _recent(_CHOIX["t"], DELAI_CHOIX):
        return "Je n'ai pas de liste de fichiers en cours. Dis-moi ce que je dois chercher."
    try:
        numero = int(numero)
    except (TypeError, ValueError):
        numero = 1
    if not 1 <= numero <= len(fichiers):
        return f"Il n'y a que {len(fichiers)} fichier{'s' if len(fichiers) > 1 else ''} dans la liste."
    chemin = fichiers[numero - 1]
    _CHOIX["t"] = time.time()
    if explorateur:
        subprocess.Popen(["explorer", f"/select,{chemin}"])
        console(f"EXPLORATEUR : {chemin}")
        return f"Je te montre {chemin.name} dans l'explorateur."
    console(f"CHOIX {numero} : {chemin}")
    action = _CHOIX["action"]
    return ouvrir(chemin, action if action in ("lire", "resumer") else "ouvrir")


@outil(
    nom="construire_index_fichiers",
    description="Construit (ou reconstruit) l'index des noms de fichiers du PC pour des "
                "recherches plus rapides. Pour 'construis l'index des fichiers', 'indexe mes "
                "fichiers', 'mets a jour l'index'.",
    final=True,
)
def construire_index_fichiers() -> str:
    if not rf.construire_index():
        return "L'index est deja en cours de construction."
    lieux = rf.dossiers_prioritaires()
    console("INDEX : construction en tache de fond (" + ", ".join(str(d) for d in lieux) + ")")

    def annoncer():
        rf._CONSTRUCTION["fil"].join()
        try:
            from core import voix
            if rf._CONSTRUCTION["erreur"]:
                voix.parler("La construction de l'index a echoue : " + rf._CONSTRUCTION["erreur"][:100])
            else:
                console(f"INDEX pret : {rf._CONSTRUCTION['nombre']} fichiers et dossiers")
                voix.parler(f"L'index des fichiers est pret : {rf._CONSTRUCTION['nombre']} "
                            "elements. Les recherches seront plus rapides.")
        except Exception:
            LOG.exception("recherche: annonce de l'index")
    import threading
    threading.Thread(target=annoncer, daemon=True).start()
    return (f"Je construis l'index de {len(lieux)} dossiers en tache de fond ; je te previens "
            "quand il est pret. Il est refait si tu me le redemandes, et ignore apres 24 heures.")


# ------------------------------------------------------------------ routage direct

_VERBES = ("trouve", "trouves", "trouver", "retrouve", "retrouver", "cherche", "chercher",
           "recherche", "localise", "localiser", "fouille", "fouiller", "explore", "explorer",
           "parcours", "parcourir")
_SIGNAUX = {"fichier", "fichiers", "document", "documents", "pdf", "docx", "word", "datasheet",
            "cv", "rapport", "photo", "photos", "image", "images", "video", "videos", "dossier",
            "presentation", "schema", "plan", "facture", "factures", "cours", "memoire",
            "notice", "manuel", "step", "stl", "projet", "script", "code", "archive", "zip",
            "fiche", "these", "contrat", "releve", "attestation", "diplome", "lettre", "excel",
            "tableur", "enregistrement", "musique", "chanson", "audio", "telechargement"}
_INTERNET = re.compile(r"\b(internet|web|google|en ligne|youtube|grabcad|amazon|wikipedia|"
                       r"site|meteo|actualite|restaurant|itineraire|recette)\b")
_RANGS = {"premier": 1, "premiere": 1, "un": 1, "1": 1, "deuxieme": 2, "second": 2, "seconde": 2,
          "deux": 2, "2": 2, "troisieme": 3, "trois": 3, "3": 3, "quatrieme": 4, "quatre": 4,
          "4": 4, "cinquieme": 5, "cinq": 5, "5": 5, "sixieme": 6, "six": 6, "6": 6,
          "septieme": 7, "sept": 7, "7": 7, "huitieme": 8, "huit": 8, "8": 8, "dernier": -1}
_OUI = {"oui", "ouais", "ok", "vas y", "d accord", "oui cherche", "oui vas y", "cherche sur internet",
        "oui sur internet", "go"}


def router_recherche(phrase, piece=""):
    if piece:
        return None
    texte = " ".join(re.sub(r"[^a-z0-9]+", " ", sans_accents(str(phrase or "").lower())).split())
    for prefixe in ("hey jarvis ", "jarvis ", "est ce que tu peux ", "tu peux ", "peux tu "):
        if texte.startswith(prefixe):
            texte = texte[len(prefixe):]
    mots = texte.split()
    if not mots:
        return None
    # 1. Internet, seulement apres un echec sur le PC et sur accord.
    if _WEB["requete"] and _recent(_WEB["t"], DELAI_WEB) and (texte in _OUI or (
            mots[0] in ("oui", "ok") and len(mots) <= 4)):
        requete = _WEB["requete"]
        _WEB.update(requete="", t=0.0)
        return "chercher_web", {"requete": requete}
    if _WEB["requete"] and _recent(_WEB["t"], DELAI_WEB) and texte in ("non", "non merci", "laisse tomber"):
        _WEB.update(requete="", t=0.0)
        return None
    # 2. Choix dans la derniere liste : « le premier », « ouvre le 2 », « ouvre-le ».
    if _CHOIX["fichiers"] and _recent(_CHOIX["t"], DELAI_CHOIX):
        explorateur = "explorateur" in mots or texte in ("ouvre le dossier", "montre le dossier")
        reste = [m for m in mots if m not in ("ouvre", "le", "la", "l", "numero", "fichier",
                                             "prends", "choisis", "lis", "montre", "dans",
                                             "explorateur", "moi", "celui", "celle", "c", "est",
                                             "oui", "affiche", "lance", "joue", "lui", "ci")]
        rangs = [_RANGS[m] for m in reste if m in _RANGS]
        if rangs and len(reste) <= 2:
            n = rangs[0] if rangs[0] > 0 else len(_CHOIX["fichiers"])
            return "ouvrir_resultat", {"numero": n, "explorateur": explorateur}
        if len(_CHOIX["fichiers"]) == 1 and texte in (
                "oui", "ouvre le", "ouvre la", "vas y", "oui ouvre le", "oui vas y", "ok",
                "montre le dans l explorateur", "ouvre le dossier", "lis le", "affiche le"):
            return "ouvrir_resultat", {"numero": 1, "explorateur": explorateur}
    # 3. Index.
    if re.search(r"\b(construis|construit|cree|refais|mets a jour|reconstruis|indexe)\b.*\bindex\b"
                 r"|\bindexe (mes|les) fichiers\b", texte):
        return "construire_index_fichiers", {}
    # 4. Demande de ressource : « trouve ma datasheet », « ou est mon CV ».
    question_ou = re.match(r"(ou (est|sont|se trouve|se trouvent|j ai mis|ai je mis|as tu mis)|"
                           r"tu sais ou (est|sont)|que contient|qu est ce qu il y a dans|"
                           r"qu y a t il dans|montre moi le contenu)\b", texte)
    if not (mots[0] in _VERBES or (mots[0] in ("moi", "me") and len(mots) > 1 and mots[1] in _VERBES)
            or question_ou):
        return None
    if _INTERNET.search(texte):
        return None                                   # demande explicite d'Internet
    # « trouve MON cv », « trouve LE moteur 4 temps » : une chose precise, donc un fichier a
    # moi ; « trouve UN bon film » reste une recherche generale (modele de conversation).
    possessif = re.search(r"\b(mon|ma|mes|notre|nos)\b", texte) or re.match(
        r"(moi |me )?\w+ (moi )?(le|la|les|l)\b", texte)
    if not (possessif or set(mots) & _SIGNAUX or re.search(r"\b(sur|dans) (mon|le) (pc|ordinateur|disque)\b", texte)):
        return None
    demande = re.sub(r"^\s*(hey\s+)?jarvis[\s,:]*", "", str(phrase).strip(), flags=re.I)
    return "chercher_fichier", {"recherche": demande, "action": "trouver"}
