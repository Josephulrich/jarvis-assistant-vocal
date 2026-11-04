"""Listes de taches et notes a la voix (stockage local : core/taches.py, SQLite).

« ajoute acheter du pain a ma liste de taches », « rappelle-moi de poster le courrier »,
« note que le code du portail est 1234 » -> enregistre.
« qu'est-ce que j'ai a faire », « ma liste de courses », « montre mes notes » -> affiche.
« j'ai fini le courrier », « coche la 2 » -> coche ; « enleve le pain » -> retire (de cote,
« remets le pain » le recupere) ; « vide ma liste de courses » -> avec confirmation.

Affichage : liste numerotee dite (les 8 premiers) + console + overlay de reponses.
"""
import logging
import re
import time

from core import taches as t
from core.rappels_phrase import comprendre
from core.registre import outil
from core.util import sans_accents
from tools.lecteur import console

LOG = logging.getLogger("jarvis.taches")

_AFFICHEE = {"ids": [], "t": 0.0}          # derniere liste lue : « coche la 2 »
_RETRAIT = {"t": 0.0}                      # dernier element retire : « remets-le »
_CHOIX = {"action": "", "ids": [], "t": 0.0}  # plusieurs correspondances : « le premier »
DELAI = 600
MAX_DIT = 8
_HEURE = re.compile(r"\b(demain|apres demain|ce soir|ce matin|cet apres midi|cette nuit|lundi|mardi|"
                    r"mercredi|jeudi|vendredi|samedi|dimanche|a midi|a minuit|dans \d+ (?:minutes?|heures?|"
                    r"jours?)|a \d{1,2} ?h|\d{1,2} ?h ?\d{0,2}|la semaine prochaine)\b")
_NOMS_LISTES = {"taches": "ta liste de tâches", "courses": "ta liste de courses",
                "idees": "tes idées", "notes": "tes notes"}


def _nom(liste):
    return _NOMS_LISTES.get(liste, f"ta liste « {liste.replace('_', ' ')} »")


def _enumerer(elements):
    return " ; ".join(f"{i}, {e.texte}" for i, e in enumerate(elements[:MAX_DIT], 1))


def _afficher(elements):
    _AFFICHEE.update(ids=[e.id for e in elements], t=time.time())
    for i, e in enumerate(elements, 1):
        console(f"  {i}. {'[x] ' if e.fait else ''}{e.texte}  ({e.liste})")


def _recent(etat):
    return etat["ids"] and time.time() - etat["t"] < DELAI


def _cible(texte="", numero=0, type=None, action=""):
    """(element, None) ou (None, message : introuvable, ou « lequel ? »)."""
    if numero:
        source = _CHOIX if _recent(_CHOIX) else _AFFICHEE
        if not _recent(source):
            return None, "Dis-moi de quel element il s'agit (je n'ai pas de liste affichee)."
        if not 1 <= int(numero) <= len(source["ids"]):
            return None, f"Il n'y a que {len(source['ids'])} element(s) dans la liste."
        identifiant = source["ids"][int(numero) - 1]
        _CHOIX.update(ids=[], t=0.0)
        return next((e for e in t.elements(faits=None) if e.id == identifiant), None), None
    trouves = t.trouver(texte, type=type)
    if not trouves:
        return None, f"Je ne trouve pas « {texte} » dans tes listes."
    if len(trouves) > 1:
        _CHOIX.update(action=action, ids=[e.id for e in trouves], t=time.time())
        return None, ("Il y en a plusieurs : " + _enumerer(trouves) + ". Lequel ? Dis « le premier », "
                      "« le deuxième »…")
    return trouves[0], None


# ------------------------------------------------------------------ outils

@outil(
    nom="ajouter_tache",
    description="Ajoute une tache a une liste locale (taches par defaut, ou courses...). Pour "
                "'ajoute X a ma liste de taches', 'mets du lait sur ma liste de courses'. "
                "Pour 'rappelle-moi...', utilise creer_rappel.",
    parametres={
        "type": "object",
        "properties": {
            "texte": {"type": "string", "description": "La tache, avec les mots de l'utilisateur."},
            "liste": {"type": "string", "description": "taches (defaut), courses, ou un autre nom de liste."},
        },
        "required": ["texte"],
    },
    final=True,
)
def ajouter_tache(texte: str = "", liste: str = "taches", **autres) -> str:
    try:
        e = t.ajouter(texte, "tache", liste or "taches")
    except ValueError:
        return "Qu'est-ce que je dois ajouter ?"
    console(f"TACHE AJOUTEE ({e.liste}) : {e.texte}")
    n = len(t.elements("tache", e.liste))
    message = f"C'est dans {_nom(e.liste)} : {e.texte}."
    if n > 1:
        message += f" Ça t'en fait {n}."
    if _HEURE.search(sans_accents(e.texte.lower())):
        message += " C'est seulement dans ta liste : pour que je te le dise, demande-moi de te le rappeler."
    return message


@outil(
    nom="afficher_taches",
    description="Lit et affiche une liste de taches (ce qu'il reste a faire). Pour 'qu'est-ce que "
                "j'ai a faire', 'ma liste de taches', 'ma liste de courses', 'qu'est-ce que je dois "
                "acheter'. liste vide = toutes les listes de taches.",
    parametres={
        "type": "object",
        "properties": {"liste": {"type": "string", "description": "taches, courses... ; vide = toutes."}},
    },
    final=True,
    affichage="toujours",
)
def afficher_taches(liste: str = "", **autres) -> str:
    liste = t.nom_liste(liste)
    a_faire = t.elements("tache", liste or None)
    hier = time.time() - 86400
    finies = [e for e in t.elements("tache", liste or None, faits=True) if e.fait_le >= hier]
    console(f"LISTE {liste or 'toutes les taches'} : {len(a_faire)} a faire, {len(finies)} cochee(s) depuis hier")
    if not a_faire:
        fin = f" Tu as coche {len(finies)} chose{'s' if len(finies) > 1 else ''} depuis hier, bravo." if finies else ""
        return ("Rien a faire dans " + (_nom(liste) if liste else "tes listes") + "." + fin)
    _afficher(a_faire)
    plusieurs = len({e.liste for e in a_faire}) > 1
    elements_dits = " ; ".join(f"{i}, {e.texte}" + (f" ({e.liste})" if plusieurs else "")
                               for i, e in enumerate(a_faire[:MAX_DIT], 1))
    reste = f" Et {len(a_faire) - MAX_DIT} autres, affiches a l'ecran." if len(a_faire) > MAX_DIT else ""
    titre = _nom(liste) if liste else "tes listes"
    n = len(a_faire)
    return f"Dans {titre}, il y a {n} chose{'s' if n > 1 else ''} a faire : {elements_dits}.{reste}"


@outil(
    nom="afficher_notes",
    description="Lit et affiche les notes enregistrees (les plus recentes). Pour 'montre mes "
                "notes', 'qu'est-ce que j'ai note', 'lis mes idees'.",
    parametres={
        "type": "object",
        "properties": {"liste": {"type": "string", "description": "notes, idees... ; vide = toutes."}},
    },
    final=True,
    affichage="toujours",
)
def afficher_notes(liste: str = "", **autres) -> str:
    notes = t.elements("note", t.nom_liste(liste) or None)
    if not notes:
        return "Tu n'as aucune note pour l'instant. Dis par exemple « note que le code du portail est 1234 »."
    recentes = list(reversed(notes))[:10]
    _afficher(recentes)
    n = len(notes)
    dites = " ; ".join(f"{i}, {e.texte}" for i, e in enumerate(recentes[:MAX_DIT], 1))
    return (f"Tu as {n} note{'s' if n > 1 else ''}. Les plus recentes : {dites}."
            + (" Les autres sont a l'ecran." if n > MAX_DIT else ""))


@outil(
    nom="terminer_tache",
    description="Coche une tache comme faite. Pour 'j'ai fini X', 'c'est fait pour X', 'coche la 2', "
                "'j'ai achete le pain'. numero = position dans la derniere liste lue.",
    parametres={
        "type": "object",
        "properties": {
            "texte": {"type": "string", "description": "La tache (quelques mots suffisent)."},
            "numero": {"type": "integer", "description": "Numero dans la derniere liste lue."},
        },
    },
    final=True,
)
def terminer_tache(texte: str = "", numero: int = 0, **autres) -> str:
    e, message = _cible(texte, numero, type="tache", action="terminer")
    if e is None:
        return message
    if e.fait:
        return f"« {e.texte} » etait deja cochee."
    t.cocher(e.id)
    console(f"TACHE COCHEE : {e.texte}")
    reste = len(t.elements("tache", e.liste))
    return (f"Bien joue, « {e.texte} » est cochee. "
            + (f"Il reste {reste} chose{'s' if reste > 1 else ''} dans {_nom(e.liste)}." if reste
               else f"{_nom(e.liste).capitalize()} est vide."))


@outil(
    nom="enlever_element",
    description="Retire une tache ou une note d'une liste (elle est mise de cote, recuperable). "
                "Pour 'enleve X de ma liste', 'supprime la note sur X', 'retire le 3'.",
    parametres={
        "type": "object",
        "properties": {
            "texte": {"type": "string", "description": "L'element (quelques mots suffisent)."},
            "numero": {"type": "integer", "description": "Numero dans la derniere liste lue."},
        },
    },
    final=True,
)
def enlever_element(texte: str = "", numero: int = 0, **autres) -> str:
    e, message = _cible(texte, numero, action="enlever")
    if e is None:
        return message
    t.supprimer(e.id)
    _RETRAIT["t"] = time.time()
    console(f"RETIRE ({e.liste}) : {e.texte}")
    return f"J'ai retire « {e.texte} » de {_nom(e.liste)}. Dis « remets-le » si c'etait une erreur."


@outil(
    nom="remettre_element",
    description="Remet un element retire par erreur. Pour 'remets-le', 'annule, remets le pain'.",
    parametres={"type": "object", "properties": {"texte": {"type": "string"}}},
    final=True,
)
def remettre_element(texte: str = "", **autres) -> str:
    candidats = t.supprimes_recents(texte)
    if not candidats:
        return "Je ne trouve rien a remettre."
    e = t.restaurer(candidats[0].id)
    console(f"REMIS ({e.liste}) : {e.texte}")
    return f"C'est remis dans {_nom(e.liste)} : {e.texte}."


@outil(
    nom="vider_liste",
    description="Vide une liste entiere (ou seulement ses taches cochees). Pour 'vide ma liste de "
                "courses', 'efface les taches terminees'. Demande confirmation.",
    parametres={
        "type": "object",
        "properties": {
            "liste": {"type": "string", "description": "taches, courses..."},
            "seulement_faits": {"type": "boolean", "description": "true = seulement les cochees."},
        },
        "required": ["liste"],
    },
    confirmation=True,
    annonce=lambda a: (f"Je vide {_nom(t.nom_liste(a.get('liste') or 'taches'))}"
                       + (" (seulement les taches cochees)" if a.get("seulement_faits") else "")),
    final=True,
)
def vider_liste(liste: str = "taches", seulement_faits: bool = False, **autres) -> str:
    n = t.vider(liste or "taches", seulement_faits)
    console(f"LISTE VIDEE ({t.nom_liste(liste)}) : {n} element(s) mis de cote")
    if not n:
        return f"{_nom(t.nom_liste(liste)).capitalize()} etait deja vide."
    return f"C'est fait : {n} element{'s' if n > 1 else ''} retire{'s' if n > 1 else ''} de {_nom(t.nom_liste(liste))}."


# ------------------------------------------------------------------ routage direct

_LISTE = r"(?:ma |la |mes |les )?(liste de taches|liste de choses a faire|liste de courses|todo|to do|taches|courses|liste(?: \w+)?)"
_ORDINAUX = {"premier": 1, "premiere": 1, "un": 1, "deuxieme": 2, "second": 2, "seconde": 2, "deux": 2,
             "troisieme": 3, "trois": 3, "quatrieme": 4, "quatre": 4, "cinquieme": 5, "cinq": 5,
             "sixieme": 6, "six": 6, "septieme": 7, "sept": 7, "huitieme": 8, "huit": 8, "dernier": -1}


def _numero(fin):
    """« la 2 », « le deuxieme », « numero 3 » -> 2, 2, 3 ; sinon 0."""
    m = re.fullmatch(r"(?:la |le |l |numero |n )?(\d+|" + "|".join(_ORDINAUX) + r")(?: tache| element| note)?", fin.strip())
    if not m:
        return 0
    valeur = m.group(1)
    n = int(valeur) if valeur.isdigit() else _ORDINAUX[valeur]
    if n == -1:
        source = _CHOIX if _recent(_CHOIX) else _AFFICHEE
        n = len(source["ids"])
    return n


def _liste_de(fragment):
    f = fragment or ""
    if "course" in f:
        return "courses"
    m = re.search(r"liste (?:des? |d )?(\w+)", f)
    if m and m.group(1) not in ("taches", "tache", "choses"):
        return m.group(1)
    return "taches"


def router_rappel(phrase, piece=""):
    """Avant tous les autres routeurs : « rappelle-moi de regarder l'agenda ce soir » est un
    rappel, pas une lecture de l'agenda."""
    if piece:
        return None
    original = re.sub(r"^\s*(hey\s+)?jarvis[\s,:]*", "", str(phrase or "").strip(), flags=re.I)
    base = sans_accents(original.lower())
    texte = " ".join(re.sub(r"[^a-z0-9]+", " ", base).split())
    # « rappelle-moi X » (mais « rappelle-moi ce qu'on a dit » est une question a la memoire).
    m = re.match(r"\s*(?:(?:tu )?(?:peux|pourrais)(?: tu)? |peux-tu |pense a |n'oublie pas de |n oublie pas de )?"
                 r"(?:me )?(?:rappelle[- ]moi|rappeler|previens[- ]moi|prevenir|fais[- ]moi penser|"
                 r"n'oublie pas|n oublie pas|il faut que je pense)"
                 r"\s+(?:de |d'|d |a |à |que je dois |qu'il faut |que )?(.+)", base)
    if m and not re.match(r"(?:ce qu|ce dont|qui |quand |comment |pourquoi |ou |combien |quel)", m.group(1)):
        demande = comprendre(original[m.start(1):m.end(1)].strip(" ,.:;!?"))
        return "creer_rappel", {"texte": demande["texte"], "repetition": demande["repetition"],
                                "quand": demande["quand"].isoformat() if demande["quand"] else ""}
    if re.search(r"\b(quels sont|donne|dis|lis|montre|liste)( moi)? (mes|les) rappels\b|^mes rappels$", texte):
        return "mes_rappels", {}
    m = re.match(r"(?:annule|supprime|enleve|retire|arrete)(?: moi)? (?:le |mon |les |mes )?rappels?"
                 r"(?: de| du| des| d| pour)? (.+)|arrete de me rappeler(?: de| d)? (.+)", texte)
    if m:
        return "annuler_rappel", {"texte": m.group(1) or m.group(2)}
    return None


def router_taches(phrase, piece=""):
    if piece:
        return None
    route = router_rappel(phrase)
    if route:
        return route
    original = re.sub(r"^\s*(hey\s+)?jarvis[\s,:]*", "", str(phrase or "").strip(), flags=re.I)
    base = sans_accents(original.lower())          # meme longueur que l'original : on y decoupe
    texte = " ".join(re.sub(r"[^a-z0-9]+", " ", base).split())
    if not texte:
        return None

    def morceau(m, groupe):
        return original[m.start(groupe):m.end(groupe)].strip(" ,.:;!?")

    # Ajouter : « ajoute X a ma liste de taches », « mets du lait sur ma liste de courses ».
    m = re.match(r"\s*(?:ajoute|rajoute|mets|met|inscris|ecris|note)(?:-moi| moi)?\s+(.+?)\s+(?:a|à|dans|sur|sur la|en)\s+"
                 r"((?:ma |la |mes |les )?(?:liste|todo|to do|taches|courses)[\w' ]*)\s*[.!?]?$", base)
    if m:
        return "ajouter_tache", {"texte": morceau(m, 1), "liste": _liste_de(m.group(2))}
    # Noter : « note que X », « prends note : X », « note cette idee : X ».
    m = re.match(r"\s*(?:prends note|note|retiens)(?: bien)?\s*(?:que |qu'|:|,)?\s*(cette idee|une idee)?\s*[:,]?\s*(.+)", base)
    if m and not re.match(r"\s*(?:note|notes)\s+(?:du|de|sur)\s", base) and len(m.group(2).split()) >= 2:
        return "noter", {"contenu": morceau(m, 2), "categorie": "idees" if m.group(1) else "notes"}
    # Afficher.
    if re.search(r"\b(qu est ce que|qu est ce qu|quoi) (j ai|il me reste|je dois) (a faire|faire|acheter)\b"
                 r"|\b(montre|lis|affiche|donne|dis)( moi)? " + _LISTE + r"\b|^" + _LISTE + r"$"
                 r"|\bmes taches\b|\bma todo\b|\bce que j ai a faire\b", texte):
        if not re.search(r"\bnotes?\b|\bidees?\b", texte):
            return "afficher_taches", {"liste": "courses" if re.search(r"course|acheter", texte) else ""}
    if re.search(r"\b(montre|lis|affiche|donne|relis)( moi)? (mes|les|ma) (notes?|idees)\b|^mes (notes|idees)$"
                 r"|\bqu est ce que j ai note\b", texte):
        return "afficher_notes", {"liste": "idees" if "idee" in texte else ""}
    # Vider.
    m = re.match(r"(?:vide|efface|supprime|nettoie) (?:toute )?(?:ma |la )?liste(?: de| des| d)? ?(\w*)", texte)
    if m:
        return "vider_liste", {"liste": _liste_de(texte)}
    if re.match(r"(?:efface|supprime|enleve|retire|vide) (?:les|mes) (?:taches|elements) (?:terminees|faites|cochees)", texte):
        return "vider_liste", {"liste": "taches", "seulement_faits": True}
    # Choix apres « Lequel ? » : « le premier », « la 2 ».
    if _recent(_CHOIX):
        numero = _numero(texte)
        if numero:
            return ("terminer_tache" if _CHOIX["action"] == "terminer" else "enlever_element"), {"numero": numero}
    # Cocher : « j'ai fini X », « c'est fait pour X », « coche la 2 ».
    m = re.match(r"(?:j ai (?:fini|termine|fait|achete|envoye|poste|appele|regle|paye)|c est fait(?: pour)?|"
                 r"coche|j ai bien)\s+(.+)", texte)
    if m:
        fin = m.group(1)
        numero = _numero(fin)
        if numero and _recent(_AFFICHEE):
            return "terminer_tache", {"numero": numero}
        objet = re.sub(r"\s+(?:de|dans|sur) (?:ma |la )?(?:liste|taches|courses).*$", "", fin)
        if re.match(r"j ai (?:achete|envoye|poste|appele|regle|paye)", texte):
            objet = texte.split(" ", 2)[2]                 # « j'ai achete le pain » : le verbe aide
        if t.trouver(objet, type="tache"):
            return "terminer_tache", {"texte": objet}
        return None                                        # sans rapport avec une liste : ailleurs
    # Retirer : « enleve X de ma liste », « retire le 3 ».
    m = re.match(r"(?:enleve|retire|supprime|efface|raye|barre)\s+(.+)", texte)
    if m:
        fin = m.group(1)
        numero = _numero(fin)
        if numero and _recent(_AFFICHEE):
            return "enlever_element", {"numero": numero}
        explicite = re.search(r"\s+(?:de|dans|sur) (?:ma |mes |la |les )?(?:liste|taches|courses|notes|idees)", fin)
        objet = fin[:explicite.start()] if explicite else fin
        objet = re.sub(r"^(?:la note |le |la |les |l )", "", objet)
        if explicite or t.trouver(objet):
            return "enlever_element", {"texte": objet}
    # Remettre.
    m = re.match(r"(?:annule |non )?(?:remets|remet|retablis|recupere)(?: le| la| les| l)?\s*(.*)", texte)
    if m:
        objet = m.group(1) if m.group(1) not in ("", "moi") else ""
        # « remets » seul reprend la musique, sauf juste apres un retrait (« remets-le »).
        if objet and t.supprimes_recents(objet) and not re.search(r"musique|son|lecture|video", objet):
            return "remettre_element", {"texte": objet}
        if not objet and time.time() - _RETRAIT["t"] < 120:
            return "remettre_element", {"texte": ""}
    return None
