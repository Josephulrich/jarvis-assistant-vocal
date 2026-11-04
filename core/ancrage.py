"""Ancrage d'une reponse dans ses sources web : aucun nom propre invente a voix haute.

Un petit modele local recopie mal les noms (« Chevtchenko » devenu « Tchomrai ») et les
affirme ensuite avec aplomb. Avant de parler, chaque nom de la reponse doit donc se
retrouver dans les resultats de recherche ou dans la question.
"""
import difflib
import re

from core.util import sans_accents

_MOT = re.compile(r"[^\W\d_]+")
_DEBUT_DE_PHRASE = re.compile(r"(?:^|[.!?:;\n])[\s«\"(]*$")
TAILLE_MINI = 4                    # « Or », « Le » : trop courts pour etre un nom
PROXIMITE = 0.75                   # tolere une variante (Schevchenko / Shevchenko)


def _normaliser(mot):
    return sans_accents(mot.lower())


def noms_propres(texte):
    """Mots a majuscule de `texte`. En debut de phrase, la majuscule ne prouve rien :
    le mot ne compte que si un autre mot a majuscule le suit (« Harry Kane »)."""
    texte = str(texte or "")
    mots = list(_MOT.finditer(texte))
    noms = []
    for i, m in enumerate(mots):
        mot = m.group()
        if not mot[0].isupper() or len(mot) < TAILLE_MINI:
            continue
        suivant = mots[i + 1].group() if i + 1 < len(mots) else ""
        if _DEBUT_DE_PHRASE.search(texte[:m.start()]) and not suivant[:1].isupper():
            continue
        noms.append(mot)
    return noms


def source_valide(resultat):
    """Un vrai resultat de chercher_web, pas un echec de l'outil ou de la recherche."""
    if not isinstance(resultat, str):
        return False
    texte = resultat.strip()
    if texte.startswith("[CONTENU EXTERNE"):          # la balise encadre aussi les echecs
        texte = texte.split("\n", 1)[-1].strip()
    return bool(texte) and not texte.startswith(
        ("Desole", "Recherche impossible", "Aucun resultat", "La recherche web"))


def noms_absents(reponse, sources, question=""):
    """Noms propres de la reponse introuvables dans les sources et la question."""
    connus = {_normaliser(m) for m in _MOT.findall(" ".join([*map(str, sources), str(question)]))}
    return [nom for nom in noms_propres(reponse)
            if not difflib.get_close_matches(_normaliser(nom), connus, n=1, cutoff=PROXIMITE)]


def extrait_source(resultat, taille=220):
    """Le premier extrait d'un resultat de chercher_web, sans balises ni titres."""
    for ligne in str(resultat or "").splitlines():
        ligne = ligne.strip()
        if not ligne or ligne.startswith(("[", "Source :", "Date indiquée :")):
            continue
        if re.match(r"\d+\. ", ligne):        # titre du resultat
            continue
        if len(ligne) <= taille:
            return ligne
        return ligne[:taille].rsplit(" ", 1)[0] + "..."
    return ""
