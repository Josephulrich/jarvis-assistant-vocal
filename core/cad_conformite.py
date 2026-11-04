"""Conformite d'une piece CAO a la demande : les cotes dictees sont mesurees sur le solide.

Un solide valide n'est pas une piece juste. On extrait de la demande ce qui se verifie sans
ambiguite (encombrement « 100 x 60 x 8 », « 4 trous de diametre 6 », « 4 trous M3 ») et on le
compare a ce que le moteur CAO a mesure (infos.json). Ce qui n'est pas dicte n'est pas juge.
"""
import re

from core.util import sans_accents

TOLERANCE = 0.05                   # mm
_NOMBRE = r"(\d+(?:[.,]\d+)?)"
_FOIS = r"\s*(?:mm)?\s*(?:x|\*|par)\s*"
_TRIPLET = re.compile(_NOMBRE + _FOIS + _NOMBRE + _FOIS + _NOMBRE)
_MOTS = {"un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "huit": 8,
         "dix": 10, "douze": 12}
_QUANTITE = r"(\d+|" + "|".join(_MOTS) + r")"
_TROUS = re.compile(_QUANTITE + r"\s+(?:trous?|percages?|alesages?)\s+(?:traversants?\s+)?"
                    r"(?:de\s+)?(?:diametre\s+|o\s*)?(?:de\s+)?" + _NOMBRE + r"(?:\s*mm)?")
_TROUS_M = re.compile(_QUANTITE + r"\s+trous?\s+(?:de\s+passage\s+|taraudes?\s+)?(?:pour\s+vis\s+)?"
                      r"m\s?" + _NOMBRE)


def _nombre(texte):
    return float(texte.replace(",", "."))


def _quantite(texte):
    return _MOTS.get(texte, 0) or int(texte)


def _normaliser(texte):
    return " ".join(sans_accents(str(texte or "").lower().replace("ø", " o ").replace("×", "x")).split())


def exigences(demande):
    """Ce que la demande impose : {"boite": [a, b, c] | None, "trous": [(n, d)], "trous_m": [(n, d)]}."""
    texte = _normaliser(demande)
    triplets = {tuple(sorted(_nombre(v) for v in m)) for m in _TRIPLET.findall(texte)}
    return {"boite": list(next(iter(triplets))) if len(triplets) == 1 else None,  # plusieurs : ambigu
            "trous": [(_quantite(n), _nombre(d)) for n, d in _TROUS.findall(texte)],
            "trous_m": [(_quantite(n), _nombre(d)) for n, d in _TROUS_M.findall(texte)]}


def ecarts(demande, infos):
    """Ecarts entre la demande et la piece mesuree, en clair. Vide si tout est conforme."""
    voulu, trouves = exigences(demande), []
    if voulu["boite"] and infos.get("dimensions"):
        mesure = sorted(float(v) for v in infos["dimensions"])
        if any(abs(a - b) > TOLERANCE for a, b in zip(mesure, voulu["boite"])):
            trouves.append(f"encombrement mesure {_cotes(mesure)} mm au lieu de "
                           f"{_cotes(voulu['boite'])} mm")
    percages = infos.get("percages")
    if percages is None:
        return trouves
    diametres = [float(p["diametre"]) for p in percages]
    for n, d in voulu["trous"]:
        compte = sum(abs(v - d) <= TOLERANCE for v in diametres)
        if compte < n:
            trouves.append(f"{compte} trou(s) de diametre {d:g} mm mesure(s) au lieu de {n}")
    for n, d in voulu["trous_m"]:
        compte = sum(0.8 * d <= v <= 1.25 * d for v in diametres)
        if compte < n:
            trouves.append(f"{compte} trou(s) pour M{d:g} mesure(s) au lieu de {n}")
    return trouves


def verifiable(demande):
    """Vrai si la demande contient au moins une exigence mesurable."""
    voulu = exigences(demande)
    return bool(voulu["boite"] or voulu["trous"] or voulu["trous_m"])


def _cotes(valeurs):
    return " x ".join(f"{v:g}" for v in sorted(valeurs, reverse=True))
