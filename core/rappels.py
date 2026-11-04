"""Rappels dates : ils survivent aux redemarrages, et un rappel manque est dit au retour."""
import datetime as dt
import sqlite3
from contextlib import closing
from pathlib import Path

FICHIER = Path(__file__).resolve().parent.parent / "donnees" / "rappels.sqlite"


def _connexion():
    FICHIER.parent.mkdir(parents=True, exist_ok=True)
    base = sqlite3.connect(FICHIER, timeout=5)
    base.execute("CREATE TABLE IF NOT EXISTS rappels (id INTEGER PRIMARY KEY, quand TEXT NOT NULL, "
                 "texte TEXT NOT NULL, fait INTEGER NOT NULL DEFAULT 0)")
    return base


def lire_date(texte, maintenant=None):
    """Date ISO venant du modele -> datetime local. Leve ValueError si illisible."""
    maintenant = maintenant or dt.datetime.now().astimezone()
    quand = dt.datetime.fromisoformat(str(texte or "").strip().replace("Z", "+00:00"))
    return quand.astimezone() if quand.tzinfo else quand.replace(tzinfo=maintenant.tzinfo)


def ajouter(quand, texte):
    with closing(_connexion()) as base, base:
        return base.execute("INSERT INTO rappels (quand, texte) VALUES (?, ?)",
                            (quand.isoformat(), str(texte).strip())).lastrowid


def _ligne(ligne):
    return {"id": ligne[0], "quand": dt.datetime.fromisoformat(ligne[1]), "texte": ligne[2]}


def a_venir():
    with closing(_connexion()) as base:
        lignes = base.execute("SELECT id, quand, texte FROM rappels WHERE fait=0").fetchall()
    return sorted((_ligne(l) for l in lignes), key=lambda r: r["quand"])


def dus(maintenant=None):
    maintenant = maintenant or dt.datetime.now().astimezone()
    return [r for r in a_venir() if r["quand"] <= maintenant]


def marquer_fait(identifiant):
    with closing(_connexion()) as base, base:
        base.execute("UPDATE rappels SET fait=1 WHERE id=?", (identifiant,))


def annuler(texte):
    """Annule les rappels dont le texte contient ces mots. Renvoie combien."""
    besoin = str(texte or "").strip().lower()
    trouves = [r for r in a_venir() if besoin and besoin in r["texte"].lower()]
    for rappel in trouves:
        marquer_fait(rappel["id"])
    return len(trouves)


JOURS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")


def en_clair(quand, maintenant=None):
    """« demain a 18h », « mardi 12 a 9h05 » : ce qui s'entend, calcule et non recopie."""
    maintenant = maintenant or dt.datetime.now().astimezone()
    ecart = (quand.date() - maintenant.date()).days
    jour = {0: "aujourd'hui", 1: "demain", 2: "après-demain"}.get(ecart, f"{JOURS[quand.weekday()]} {quand.day}")
    return f"{jour} à {quand.hour}h{quand.minute:02d}" if quand.minute else f"{jour} à {quand.hour}h"


def sur_le_jour(quand, jour, maintenant=None):
    """Place le rappel sur le prochain « lundi » cite : ce calcul ne se confie pas au modele,
    qui recopie volontiers la date du jour."""
    nom = str(jour or "").strip().lower()
    if nom not in JOURS or JOURS[quand.weekday()] == nom:
        return quand
    maintenant = maintenant or dt.datetime.now().astimezone()
    ecart = (JOURS.index(nom) - maintenant.weekday()) % 7
    date = maintenant.date() + dt.timedelta(days=ecart or 7)
    return quand.replace(year=date.year, month=date.month, day=date.day)


def calendrier(aujourdhui, jours=8):
    """Les jours qui viennent, pour qu'un modele ne calcule pas « lundi » de tete."""
    dates = [aujourdhui + dt.timedelta(days=i) for i in range(jours)]
    return ", ".join(f"{JOURS[d.weekday()]} {d.isoformat()}" for d in dates)


def annonce(rappel, maintenant=None):
    maintenant = maintenant or dt.datetime.now().astimezone()
    retard = maintenant - rappel["quand"]
    if retard > dt.timedelta(minutes=10):
        return f"Rappel manqué, prévu {en_clair(rappel['quand'], maintenant)} : {rappel['texte']}."
    return f"Rappel : {rappel['texte']}."
