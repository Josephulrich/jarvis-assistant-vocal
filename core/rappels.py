"""Rappels dates : ils survivent aux redemarrages, et un rappel manque est dit au retour.

Un rappel peut se repeter (repetition : « quotidien », « semaine:0,2 », « minutes:120 »).
Un rappel discret (routine sante) n'est dit que si quelqu'un est devant le PC.
"""
import datetime as dt
import logging
import random
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from core.util import sans_accents

LOG = logging.getLogger("jarvis.rappels")
FICHIER = Path(__file__).resolve().parent.parent / "donnees" / "rappels.sqlite"
CRENEAUX = {"matin": (9, 0), "midi": (12, 30), "apres-midi": (15, 0), "soir": (19, 0)}
JOURNEE = (9, 22)                  # une repetition horaire ne parle pas la nuit
RETARD_MAX = dt.timedelta(hours=2)            # au-dela, une repetition manquee se tait
RETARD_MAX_DISCRET = dt.timedelta(minutes=20)


def _connexion():
    FICHIER.parent.mkdir(parents=True, exist_ok=True)
    base = sqlite3.connect(FICHIER, timeout=5)
    base.execute("CREATE TABLE IF NOT EXISTS rappels (id INTEGER PRIMARY KEY, quand TEXT NOT NULL, "
                 "texte TEXT NOT NULL, fait INTEGER NOT NULL DEFAULT 0)")
    colonnes = {colonne[1] for colonne in base.execute("PRAGMA table_info(rappels)")}
    for nom, definition in (("repetition", "TEXT NOT NULL DEFAULT ''"),
                            ("discret", "INTEGER NOT NULL DEFAULT 0")):
        if nom not in colonnes:            # base creee avant les rappels repetes
            base.execute(f"ALTER TABLE rappels ADD COLUMN {nom} {definition}")
    return base


def lire_date(texte, maintenant=None):
    """Date ISO venant du modele -> datetime local. Leve ValueError si illisible."""
    maintenant = maintenant or dt.datetime.now().astimezone()
    quand = dt.datetime.fromisoformat(str(texte or "").strip().replace("Z", "+00:00"))
    return quand.astimezone() if quand.tzinfo else quand.replace(tzinfo=maintenant.tzinfo)


def ajouter(quand, texte, repetition="", discret=False):
    with closing(_connexion()) as base, base:
        return base.execute("INSERT INTO rappels (quand, texte, repetition, discret) VALUES (?, ?, ?, ?)",
                            (quand.isoformat(), str(texte).strip(), repetition, int(discret))).lastrowid


def _ligne(ligne):
    return {"id": ligne[0], "quand": dt.datetime.fromisoformat(ligne[1]), "texte": ligne[2],
            "repetition": ligne[3], "discret": bool(ligne[4])}


def a_venir():
    with closing(_connexion()) as base:
        lignes = base.execute("SELECT id, quand, texte, repetition, discret FROM rappels "
                              "WHERE fait=0").fetchall()
    return sorted((_ligne(l) for l in lignes), key=lambda r: r["quand"])


def dus(maintenant=None):
    maintenant = maintenant or dt.datetime.now().astimezone()
    return [r for r in a_venir() if r["quand"] <= maintenant]


def marquer_fait(identifiant):
    with closing(_connexion()) as base, base:
        base.execute("UPDATE rappels SET fait=1 WHERE id=?", (identifiant,))


def annuler(texte):
    """Annule les rappels dont le texte contient ces mots. Renvoie combien."""
    besoin = sans_accents(str(texte or "").strip().lower())
    trouves = [r for r in a_venir() if besoin and besoin in sans_accents(r["texte"].lower())]
    for rappel in trouves:
        marquer_fait(rappel["id"])
    return len(trouves)


def normaliser_repetition(valeur):
    """Forme stockee, ou "" si la repetition n'est pas comprise."""
    texte = str(valeur or "").strip().lower()
    if texte == "quotidien":
        return texte
    minutes = re.fullmatch(r"minutes:(\d{1,4})", texte)
    if minutes and 5 <= int(minutes.group(1)) <= 1440:
        return texte
    semaine = re.fullmatch(r"semaine:([0-6](?:,[0-6])*)", texte)
    return "semaine:" + ",".join(sorted(set(semaine.group(1).split(",")))) if semaine else ""


def _a_heure(date, heure):
    """Date locale : recalculee a chaque fois, pour tenir l'heure apres un changement d'heure."""
    return dt.datetime.combine(date, heure).astimezone()


def suivant(quand, repetition, apres):
    """Prochaine occurrence strictement apres « apres »."""
    if repetition.startswith("minutes:"):
        prochain = max(quand, apres) + dt.timedelta(minutes=int(repetition.split(":")[1]))
        debut = dt.time(JOURNEE[0])
        if prochain.hour < JOURNEE[0]:
            return _a_heure(prochain.date(), debut)
        if prochain.hour >= JOURNEE[1]:
            return _a_heure(prochain.date() + dt.timedelta(days=1), debut)
        return prochain
    jours = range(7) if repetition == "quotidien" else [int(j) for j in repetition.split(":")[1].split(",")]
    for ecart in range(9):
        date = apres.date() + dt.timedelta(days=ecart)
        candidat = _a_heure(date, quand.astimezone().time().replace(tzinfo=None))
        if date.weekday() in jours and candidat > apres:
            return candidat
    raise ValueError(f"repetition invalide : {repetition}")


def creneau(maintenant=None):
    """Aucune heure donnee : le prochain moment de la journee, au moins une heure plus tard."""
    maintenant = maintenant or dt.datetime.now().astimezone()
    limite = maintenant + dt.timedelta(hours=1)
    for ecart in (0, 1):
        date = maintenant.date() + dt.timedelta(days=ecart)
        for heure, minute in CRENEAUX.values():
            candidat = _a_heure(date, dt.time(heure, minute))
            if candidat >= limite:
                return candidat
    raise ValueError("aucun creneau")


def accomplir(rappel, maintenant):
    """Apres l'annonce : fini, ou replanifie s'il se repete."""
    if not rappel["repetition"]:
        marquer_fait(rappel["id"])
        return
    with closing(_connexion()) as base, base:
        base.execute("UPDATE rappels SET quand=? WHERE id=?",
                     (suivant(rappel["quand"], rappel["repetition"], maintenant).isoformat(), rappel["id"]))


def a_taire(rappel, maintenant, present=True):
    """Passer sous silence : « va dormir » n'a aucun sens le lendemain, ni dans une piece vide."""
    if not rappel["repetition"]:
        return False                       # un rappel unique est toujours dit, meme en retard
    if rappel["discret"] and not present:
        return True
    limite = RETARD_MAX_DISCRET if rappel["discret"] else RETARD_MAX
    return maintenant - rappel["quand"] > limite


def semer(routine, maintenant=None):
    """Pose une fois les rappels de la routine ; un rappel annule ne revient pas."""
    maintenant = maintenant or dt.datetime.now().astimezone()
    with closing(_connexion()) as base:
        deja = {ligne[0] for ligne in base.execute("SELECT texte FROM rappels WHERE discret=1")}
    for entree in routine or []:
        try:
            texte = str(entree["texte"]).strip()
            if not texte or texte in deja:
                continue
            if entree.get("toutes_minutes"):
                repetition = normaliser_repetition(f"minutes:{int(entree['toutes_minutes'])}")
                quand = suivant(maintenant, repetition, maintenant)
            else:
                repetition = "quotidien"
                heure = dt.time.fromisoformat(str(entree["heure"]))
                quand = suivant(_a_heure(maintenant.date(), heure), repetition, maintenant)
            ajouter(quand, texte, repetition, discret=True)
        except (KeyError, TypeError, ValueError, IndexError, AttributeError):
            LOG.error("Routine ignoree, entree invalide : %r", entree)


JOURS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")


def _heure_dite(quand):
    return f"{quand.hour}h{quand.minute:02d}" if quand.minute else f"{quand.hour}h"


def repetition_en_clair(quand, repetition):
    """« tous les jours a 23h30 », « toutes les 2 heures », « chaque lundi et jeudi a 8h »."""
    if repetition.startswith("minutes:"):
        minutes = int(repetition.split(":")[1])
        if minutes % 60:
            return f"toutes les {minutes} minutes"
        return "toutes les heures" if minutes == 60 else f"toutes les {minutes // 60} heures"
    if repetition == "quotidien":
        return f"tous les jours à {_heure_dite(quand)}"
    jours = [int(j) for j in repetition.split(":")[1].split(",")]
    if jours == [0, 1, 2, 3, 4]:
        return f"du lundi au vendredi à {_heure_dite(quand)}"
    noms = [JOURS[j] for j in jours]
    liste = noms[0] if len(noms) == 1 else ", ".join(noms[:-1]) + " et " + noms[-1]
    return f"chaque {liste} à {_heure_dite(quand)}"


def en_clair(quand, maintenant=None):
    """« demain a 18h », « mardi 12 a 9h05 » : ce qui s'entend, calcule et non recopie."""
    maintenant = maintenant or dt.datetime.now().astimezone()
    ecart = (quand.date() - maintenant.date()).days
    jour = {0: "aujourd'hui", 1: "demain", 2: "après-demain"}.get(ecart, f"{JOURS[quand.weekday()]} {quand.day}")
    return f"{jour} à {_heure_dite(quand)}"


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


_A_TOI = ((r"\bmes\b", "tes"), (r"\bmon\b", "ton"), (r"\bma\b", "ta"), (r"\bm['’]", "t'"),
          (r"\bme\b", "te"), (r"\bmoi\b", "toi"))


def _a_toi(texte):
    """Ce que tu as dit, redit par Jarvis : « prendre mes vitamines » -> « prendre tes vitamines »."""
    texte = str(texte).strip().rstrip(".")
    for motif, remplacement in _A_TOI:
        texte = re.sub(motif, remplacement, texte)
    return texte


def _est_une_action(texte):
    """« boire de l'eau », « t'etirer » : commence par un verbe a l'infinitif."""
    mot = re.split(r"\s", sans_accents(texte.lower().split("'")[-1 if texte[:2].lower() in ("t'", "s'") else 0]))[0]
    return bool(re.fullmatch(r"[a-z-]+(?:er|ir|re|oir)", mot))


def _de(texte):
    return ("d'" if re.match(r"[aeiouyh]", sans_accents(texte[0].lower())) else "de ") + texte


def moment_parle(quand, maintenant=None):
    """« dans 2 minutes », « ce soir à 21h », « demain à 9h » : comme on le dirait."""
    maintenant = maintenant or dt.datetime.now().astimezone()
    minutes = round((quand - maintenant).total_seconds() / 60)
    if minutes < 60 and quand.date() == maintenant.date():
        return "dans une minute" if minutes <= 1 else f"dans {minutes} minutes"
    if quand.date() != maintenant.date():
        return en_clair(quand, maintenant)
    partie = "ce matin" if quand.hour < 12 else "cet après-midi" if quand.hour < 18 else "ce soir"
    return f"{partie} à {_heure_dite(quand)}"


def confirmation(texte, quand, maintenant=None, repetition=""):
    """Ce que Jarvis repond quand on lui confie un rappel."""
    moment = repetition_en_clair(quand, repetition) if repetition else moment_parle(quand, maintenant)
    sujet = _a_toi(texte)
    debut = random.choice(("Ça marche", "Pas de souci", "OK", "Compte sur moi"))
    if _est_une_action(sujet):
        return f"{debut}, je te fais penser à {sujet} {moment}."
    return f"{debut}, je te le rappelle {moment}."


def annonce(rappel, maintenant=None):
    maintenant = maintenant or dt.datetime.now().astimezone()
    sujet = _a_toi(rappel["texte"])
    action = _est_une_action(sujet)
    if maintenant - rappel["quand"] > dt.timedelta(minutes=10):
        prevu = en_clair(rappel["quand"], maintenant)
        if action:
            return f"Je devais te rappeler {_de(sujet)}, c'était prévu {prevu}. Je n'étais pas là, désolé."
        return f"Je n'étais pas là pour te le dire {prevu} : {sujet}."
    if action:
        return random.choice((f"Hé, pense à {sujet}.", f"Au fait, n'oublie pas {_de(sujet)}.",
                              f"C'est le moment {_de(sujet)}.", f"Comme promis : pense à {sujet}."))
    return random.choice((f"Au fait, {sujet}.", f"Hé, {sujet}."))
