"""Comprend « demain a 9h », « tous les soirs », « dans 20 minutes » sans appeler de modele.

Le calcul d'une date ne se confie pas au LLM : il recopie volontiers le jour courant, et
un rappel doit marcher en local, instantanement.
"""
import datetime as dt
import re

from core import rappels
from core.util import sans_accents

NOMBRES = {"un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7,
           "huit": 8, "neuf": 9, "dix": 10, "onze": 11, "douze": 12, "quinze": 15, "vingt": 20,
           "trente": 30, "quarante": 40, "cinquante": 50}
_N = r"(\d{1,3}|" + "|".join(NOMBRES) + ")"
_JOUR = "|".join(rappels.JOURS)
_PERIODE = r"(?:\s+(?:au\s+)?(matin|midi|apres[- ]midi|soir))?"
_PAS_UN_COMPLEMENT = r"(?<!\bde )(?<!\bdu )(?<!\bd')"     # « la reunion de vendredi » n'est pas une date
_PERIODES = {"matin": "matin", "midi": "midi", "soir": "soir", "apres-midi": "apres-midi",
             "apres midi": "apres-midi"}
_RELIANT = re.compile(r"^(?:(?:et|,)\s+)?(?:de\s+|d['’]|que je dois\s+|qu['’]il faut\s+|que\s+|a\s+|à\s+)",
                      re.I)


def _nombre(texte):
    return NOMBRES[texte] if texte in NOMBRES else int(texte)


def _heure(base, prendre):
    """(heure, minute) citees, ou None. « dormir 8 heures » n'est pas une heure : il faut un « a »."""
    m = prendre(r"\b(?:a|vers|pour|des)\s+(midi|minuit)\b")
    if m:
        return (12, 0) if m.group(1) == "midi" else (0, 0)
    m = prendre(r"\b(?:a|vers|pour|des)\s+" + _N + r"\s?(?:h|heures?)(?:\s?(\d{2}))?(?:\s+et\s+(demie|quart))?\b")
    if not m:
        return None
    heure, minute = _nombre(m.group(1)), int(m.group(2) or 0)
    minute = {"demie": 30, "quart": 15}.get(m.group(3), minute)
    return (heure, minute) if heure < 24 and minute < 60 else None


def _texte_restant(original, zones):
    for debut, fin in sorted(zones, reverse=True):
        original = original[:debut] + " " + original[fin:]
    texte = " ".join(original.split()).strip(" ,.;:!?")
    texte = _RELIANT.sub("", texte)
    return re.sub(r"\s+(?:a|à|de|pour)$", "", texte).strip(" ,.;:!?")


def comprendre(phrase, maintenant=None):
    """{texte, quand (datetime ou None si aucun moment n'est cite), repetition}."""
    maintenant = maintenant or dt.datetime.now().astimezone()
    original = str(phrase or "").strip()
    base = sans_accents(original.lower())
    if len(base) != len(original):      # les positions servent a decouper l'original
        base = original.lower()
    zones = []

    def prendre(motif):
        m = re.search(motif, base)
        if m:
            zones.append(m.span())
        return m

    def resultat(quand=None, repetition=""):
        return {"texte": _texte_restant(original, zones), "quand": quand, "repetition": repetition}

    m = prendre(r"\bdans\s+(?:(une demi[- ]heure)|(un quart d.heure)|" + _N + r"\s?(minutes?|min|heures?|h|jours?))\b")
    if m:
        if m.group(1) or m.group(2):
            minutes = 30 if m.group(1) else 15
        else:
            minutes = _nombre(m.group(3)) * {"m": 1, "h": 60, "j": 1440}[m.group(4)[0]]
        return resultat(maintenant + dt.timedelta(minutes=minutes))

    m = prendre(r"\btoutes\s+les\s+(?:" + _N + r"\s+)?(minutes?|heures?)\b")
    if m:
        nombre = _nombre(m.group(1)) if m.group(1) else 1
        repetition = rappels.normaliser_repetition(f"minutes:{nombre * (60 if m.group(2)[0] == 'h' else 1)}")
        return resultat(None, repetition)

    repetition, periode, date, jour = "", None, None, None
    m = prendre(r"\b(?:tous les|chaque)\s+(jours?|matins?|midis?|soirs?)\b(?:\s+de la semaine)?")
    if m:
        repetition = "quotidien"
        periode = m.group(1).rstrip("s")
        periode = None if periode == "jour" else periode
    elif prendre(r"\b(?:du lundi au vendredi|en semaine)\b"):
        repetition = "semaine:0,1,2,3,4"
    else:
        m = prendre(r"\b(?:tous les|chaque)\s+(" + _JOUR + r")s?((?:\s+et\s+(?:le\s+)?(?:" + _JOUR + r")s?)*)" + _PERIODE)
        if m:
            cites = [m.group(1)] + re.findall(_JOUR, m.group(2) or "")
            repetition = "semaine:" + ",".join(str(rappels.JOURS.index(j)) for j in cites)
            periode = m.group(3)
    if not repetition:
        m = prendre(r"\b(aujourd['’]hui|ce matin|ce midi|cet apres[- ]midi|ce soir)\b")
        if m:
            date = maintenant.date()
            mot = m.group(1).split(" ", 1)
            periode = mot[1] if len(mot) > 1 else None
        else:
            m = prendre(_PAS_UN_COMPLEMENT + r"\b(apres[- ]demain|demain)\b" + _PERIODE)
            if m:
                date = maintenant.date() + dt.timedelta(days=1 if m.group(1) == "demain" else 2)
                periode = m.group(2)
            else:
                m = prendre(_PAS_UN_COMPLEMENT + r"\b(?:(?:ce|le)\s+)?(" + _JOUR + r")(?:\s+prochain)?\b" + _PERIODE)
                if m:
                    jour = rappels.JOURS.index(m.group(1))
                    periode = m.group(2)

    heure = _heure(base, prendre)
    periode = _PERIODES.get(periode)
    if heure and periode in ("soir", "apres-midi") and heure[0] < 12:
        heure = (heure[0] + 12, heure[1])          # « a 8h ce soir »
    if not heure and periode:
        heure = rappels.CRENEAUX[periode]
    if not (heure or date or jour is not None or repetition):
        return resultat()

    moment = dt.time(*(heure or rappels.CRENEAUX["matin"]))
    if jour is not None:
        date = maintenant.date() + dt.timedelta(days=(jour - maintenant.weekday()) % 7)
    quand = dt.datetime.combine(date or maintenant.date(), moment).astimezone()
    if quand <= maintenant and periode == "soir" and date == maintenant.date() and maintenant.hour < 23:
        quand = maintenant + dt.timedelta(hours=1)  # « ce soir » dit a 21h : c'est encore ce soir
    if quand <= maintenant and not repetition:     # « a 8h » dit a 15h : le prochain 8h
        quand += dt.timedelta(days=7 if jour is not None else 1)
    return resultat(quand, repetition)
