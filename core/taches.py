"""Taches et notes stockees localement (SQLite), persistantes entre les sessions.

    ajouter(texte, type, liste, source)   -> Element
    elements(type, liste, faits=False)    -> [Element] (les plus anciens d'abord)
    trouver(texte, type, liste)           -> [Element] les plus proches (mots en commun)
    cocher(id) / supprimer(id) / restaurer(id) / vider(liste)

Fichier : donnees/taches.sqlite (jamais versionne). Rien n'est efface pour de bon :
« enlever » met l'element de cote (supprime=1), « remettre » le recupere ; une tache
« finie » est cochee (fait=1, date gardee).
"""
import re
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from core.util import sans_accents

FICHIER = Path(__file__).resolve().parent.parent / "donnees" / "taches.sqlite"
_VERROU = threading.Lock()

_VIDES = {"le", "la", "les", "l", "un", "une", "des", "du", "de", "d", "a", "au", "aux", "et",
          "pour", "mon", "ma", "mes", "ton", "ta", "tes", "ce", "cette", "en", "y", "faire", "fait"}


@dataclass
class Element:
    id: int
    type: str            # tache | note
    liste: str           # taches, courses, idees, notes...
    texte: str
    fait: bool
    cree: float
    fait_le: float
    source: str


def _connexion():
    FICHIER.parent.mkdir(parents=True, exist_ok=True)
    base = sqlite3.connect(FICHIER)
    base.execute("""CREATE TABLE IF NOT EXISTS elements (
        id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT NOT NULL, liste TEXT NOT NULL,
        texte TEXT NOT NULL, fait INTEGER DEFAULT 0, supprime INTEGER DEFAULT 0,
        cree REAL NOT NULL, fait_le REAL DEFAULT 0, source TEXT DEFAULT 'voix')""")
    return base


def _element(ligne):
    i, type_, liste, texte, fait, cree, fait_le, source = ligne
    return Element(i, type_, liste, texte, bool(fait), cree, fait_le or 0.0, source or "")


_COLONNES = "id, type, liste, texte, fait, cree, fait_le, source"


def nom_liste(liste):
    """« Liste de courses » -> « courses » ; vide -> ""."""
    liste = sans_accents(str(liste or "").lower())
    liste = re.sub(r"\b(ma|la|mes|les|liste|listes|de|des|du|a|faire)\b", " ", liste)
    liste = "".join(c for c in liste if c.isalnum() or c == " ").strip().replace(" ", "_")
    return {"tache": "taches", "todo": "taches", "to_do": "taches", "course": "courses",
            "idee": "idees", "note": "notes"}.get(liste, liste)


def ajouter(texte, type="tache", liste="", source="voix"):
    texte = " ".join(str(texte or "").split()).strip(" .")
    if not texte:
        raise ValueError("rien a ajouter")
    type = "note" if type == "note" else "tache"
    liste = nom_liste(liste) or ("taches" if type == "tache" else "notes")
    with _VERROU, _connexion() as base:
        curseur = base.execute("INSERT INTO elements (type, liste, texte, cree, source) VALUES (?,?,?,?,?)",
                               (type, liste, texte[:500], time.time(), source))
        return _element(base.execute(f"SELECT {_COLONNES} FROM elements WHERE id=?",
                                     (curseur.lastrowid,)).fetchone())


def elements(type=None, liste=None, faits=False, depuis=0.0):
    """Elements non supprimes ; faits=False : seulement ceux a faire ; None : tous."""
    conditions, valeurs = ["supprime=0"], []
    if type:
        conditions.append("type=?")
        valeurs.append(type)
    if liste:
        conditions.append("liste=?")
        valeurs.append(nom_liste(liste))
    if faits is not None:
        conditions.append("fait=?")
        valeurs.append(1 if faits else 0)
    if depuis:
        conditions.append("cree>=?")
        valeurs.append(depuis)
    with _VERROU, _connexion() as base:
        lignes = base.execute(f"SELECT {_COLONNES} FROM elements WHERE {' AND '.join(conditions)} "
                              "ORDER BY cree, id", valeurs).fetchall()
    return [_element(l) for l in lignes]


def listes():
    """{liste: nombre d'elements a faire / notes}."""
    with _VERROU, _connexion() as base:
        return dict(base.execute("SELECT liste, COUNT(*) FROM elements WHERE supprime=0 AND fait=0 "
                                 "GROUP BY liste ORDER BY liste").fetchall())


def _mots(texte):
    mots = re.sub(r"[^a-z0-9]+", " ", sans_accents(str(texte).lower())).split()
    return [m for m in mots if m not in _VIDES]


def _proche(a, b):
    return a == b or (len(a) >= 4 and len(b) >= 4 and (a.startswith(b[:4]) or b.startswith(a[:4])))


def trouver(texte, type=None, liste=None, faits=False):
    """Elements dont le texte partage le plus de mots avec `texte` (pluriels et
    conjugaisons tolerees : « courrier » trouve « poster le courrier »). [] si aucun."""
    cherches = _mots(texte)
    if not cherches:
        return []
    notes = []
    for e in elements(type, liste, faits):
        mots = _mots(e.texte)
        commun = sum(1 for c in cherches if any(_proche(c, m) for m in mots))
        if commun:
            notes.append((commun / len(cherches) + commun / max(1, len(mots)) * 0.5, e))
    if not notes:
        return []
    meilleur = max(n for n, _ in notes)
    if meilleur < 0.5:
        return []
    return [e for n, e in sorted(notes, key=lambda x: -x[0]) if n >= meilleur - 1e-9]


def _changer(identifiant, **champs):
    with _VERROU, _connexion() as base:
        base.execute(f"UPDATE elements SET {', '.join(f'{k}=?' for k in champs)} WHERE id=?",
                     (*champs.values(), identifiant))
        ligne = base.execute(f"SELECT {_COLONNES} FROM elements WHERE id=?", (identifiant,)).fetchone()
    return _element(ligne) if ligne else None


def cocher(identifiant):
    return _changer(identifiant, fait=1, fait_le=time.time())


def decocher(identifiant):
    return _changer(identifiant, fait=0, fait_le=0)


def supprimer(identifiant):
    return _changer(identifiant, supprime=1)


def restaurer(identifiant):
    return _changer(identifiant, supprime=0)


def supprimes_recents(texte="", limite=20):
    """Elements mis de cote, les plus recents d'abord (pour « remets ... »)."""
    with _VERROU, _connexion() as base:
        lignes = base.execute(f"SELECT {_COLONNES} FROM elements WHERE supprime=1 ORDER BY id DESC "
                              "LIMIT ?", (limite,)).fetchall()
    tous = [_element(l) for l in lignes]
    if not texte:
        return tous
    cherches = _mots(texte)
    return [e for e in tous if any(_proche(c, m) for c in cherches for m in _mots(e.texte))]


def vider(liste, seulement_faits=False):
    """Met de cote toute une liste (ou seulement ses elements faits). Renvoie le nombre."""
    with _VERROU, _connexion() as base:
        requete = "UPDATE elements SET supprime=1 WHERE supprime=0 AND liste=?"
        if seulement_faits:
            requete += " AND fait=1"
        return base.execute(requete, (nom_liste(liste),)).rowcount
