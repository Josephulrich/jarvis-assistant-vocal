"""Calcul d'ingenieur exact, avec unites : Jarvis ne calcule jamais « de tete ».

Un modele de langage se trompe sur l'arithmetique. Ici, il ecrit l'expression
(« 2 * 15 m * 10 A * 0,0175 ohm*mm²/m / 2,5 mm² ») et pint la resout exactement,
unites comprises ; une incoherence d'unites (des metres + des secondes) est
signalee au lieu d'etre inventee.

Securite : pint analyse l'expression avec son propre interpreteur (jamais eval).
On filtre en plus en amont : caracteres d'expression seulement, longueur bornee,
exposants numeriques bornes (« 10**10**10 » bloquerait la machine).
"""
import math
import re

LONGUEUR_MAX = 300
EXPOSANT_MAX = 64
CHIFFRES = 4

_AUTORISES = re.compile(r"^[0-9A-Za-zµΩ°_ .,+\-*/^()%²³×÷·√€$]+$")
_EXPOSANT = re.compile(r"(\*\*|\^)\s*(\(?\s*[-+]?[0-9.]+\s*(/\s*[0-9.]+\s*)?\)?)?")

_ureg = None


class ErreurCalcul(ValueError):
    """Expression refusee ou impossible a evaluer (message lisible)."""


def _registre():
    global _ureg
    if _ureg is None:
        import pint
        _ureg = pint.UnitRegistry(autoconvert_offset_to_baseunit=True)
        _ureg.formatter.default_format = "~P"
        _ureg.define("euro = [euro] = EUR")          # monnaies : pas de taux de change
        _ureg.define("dollar = [dollar] = USD")
    return _ureg


def normaliser(expression):
    """Notation francaise et typographique -> notation pint."""
    e = str(expression or "").strip()
    e = re.sub(r"(?<=\d),(?=\d)", ".", e)                 # 2,5 -> 2.5
    e = e.replace("×", "*").replace("·", "*").replace("÷", "/")
    e = e.replace("²", "**2").replace("³", "**3").replace("^", "**")
    e = e.replace("Ω", " ohm").replace("°C", " degC").replace("°F", " degF")
    e = e.replace("°", " degree")
    e = e.replace("€", " EUR").replace("$", " USD")
    e = _racines(e)
    e = re.sub(r"(?<![\w.])(\d+(?:\.\d+)?)\s*%", r"(\1/100)", e)   # 20 % -> (20/100)
    # « 2000 W / 230 V » : pour pint, la juxtaposition se lit apres la division,
    # soit (2000 W / 230) * V. Chaque « nombre unite » forme donc un bloc.
    e = _NOMBRE_UNITE.sub(r"(\1 \2)", e)
    return " ".join(e.split())


_NOMBRE_UNITE = re.compile(
    r"(?<![\w.)])(\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\s*([A-Za-zµ][A-Za-z0-9µ_]*(?:\s*\*\*\s*\d+)?)")


def _racines(e):
    """√2 -> (2)**0.5 ; √(x + y) -> (x + y)**0.5 (pint n'a pas de fonctions)."""
    while "√" in e:
        i = e.index("√")
        reste = e[i + 1:].lstrip()
        if reste.startswith("("):
            profondeur = 0
            for j, c in enumerate(reste):
                profondeur += (c == "(") - (c == ")")
                if profondeur == 0:
                    break
            else:
                raise ErreurCalcul("Parenthese non fermee apres la racine.")
            dedans, apres = reste[1:j], reste[j + 1:]
        else:
            m = re.match(r"[0-9.]+", reste)
            if not m:
                raise ErreurCalcul("La racine doit porter sur un nombre ou une parenthese.")
            dedans, apres = m.group(), reste[m.end():]
        e = e[:i] + f"({dedans})**0.5" + apres
    return e


def _lire_exposant(texte):
    """« 2 », « -1 », « (1/2) », « 0.5 » -> nombre ; autre chose -> None."""
    t = texte.replace(" ", "").strip("()")
    try:
        if "/" in t:
            haut, bas = t.split("/", 1)
            return float(haut) / float(bas)
        return float(t)
    except (ValueError, ZeroDivisionError):
        return None


def _verifier(brute, e):
    if not brute:
        raise ErreurCalcul("Expression vide.")
    if len(brute) > LONGUEUR_MAX:
        raise ErreurCalcul(f"Expression trop longue (plus de {LONGUEUR_MAX} caracteres).")
    if not _AUTORISES.match(brute) or "__" in brute:
        raise ErreurCalcul("Caracteres non autorises : seulement des nombres, des unites "
                           "et des operateurs.")
    for m in _EXPOSANT.finditer(e):
        valeur = m.group(2)
        if valeur is None:
            raise ErreurCalcul("Exposant non numerique refuse (ex. x**2 accepte, x**y non).")
        nombre = _lire_exposant(valeur)
        if nombre is None or abs(nombre) > EXPOSANT_MAX:
            raise ErreurCalcul(f"Exposant trop grand (maximum {EXPOSANT_MAX}).")
        if e[m.end():].lstrip().startswith(("**", "^")):
            raise ErreurCalcul("Puissances enchainees refusees.")


_DERIVEES = ("V", "A", "W", "J", "N", "Pa", "ohm", "Hz", "C", "F", "H", "T", "Wb", "S")


def _simplifier(ureg, q):
    """Unite composee (W/V, kg·m/s²) -> unite derivee usuelle (A, N) si elle existe.
    Une unite simple choisie par l'utilisateur (Wh, km/h) est gardee telle quelle."""
    symbole = f"{q.units:~P}"
    if not any(c in symbole for c in "/·⋅*"):
        return q
    if q.dimensionality == ureg("J").dimensionality and "h" in symbole.replace("⋅", " ").split():
        return q.to("Wh")                  # V·A·h : des wattheures, plus parlant que des kJ
    for nom in _DERIVEES:
        if q.dimensionality == ureg(nom).dimensionality:
            return q.to(nom)
    return q.to_reduced_units()


def _arrondir(x, chiffres=CHIFFRES):
    if x == 0 or not math.isfinite(x):
        return x
    return round(x, chiffres - 1 - int(math.floor(math.log10(abs(x)))))


def formater_nombre(x):
    """4 chiffres significatifs, virgule decimale, sans zeros inutiles."""
    x = _arrondir(float(x))
    if x != 0 and (abs(x) >= 1e7 or abs(x) < 1e-4):
        mantisse, exposant = f"{x:.{CHIFFRES - 1}e}".split("e")
        return f"{mantisse.rstrip('0').rstrip('.').replace('.', ',')} × 10^{int(exposant)}"
    texte = f"{x:.10f}".rstrip("0").rstrip(".")
    entier, _, decimales = texte.partition(".")
    signe = "-" if entier.startswith("-") else ""
    entier = entier.lstrip("-")
    groupes = f"{int(entier):,}".replace(",", " ")      # espace des milliers
    return signe + groupes + (f",{decimales}" if decimales else "")


def calculer(expression, unite=""):
    """Evalue `expression` (unites permises), convertie en `unite` si donnee.

    Renvoie {"valeur": float, "unite": str, "texte": "2,1 V", "expression": str}.
    Leve ErreurCalcul avec un message clair sinon."""
    import pint
    brute = str(expression or "").strip()
    e = normaliser(brute)
    _verifier(brute, e)
    ureg = _registre()
    try:
        resultat = ureg.parse_expression(e)
        if not isinstance(resultat, ureg.Quantity):
            resultat = ureg.Quantity(resultat)
        if unite:
            cible = normaliser(unite)
            _verifier(unite, cible)
            resultat = resultat.to(cible)
        elif not resultat.dimensionless:
            resultat = _simplifier(ureg, resultat).to_compact()
    except pint.DimensionalityError as err:
        raise ErreurCalcul(f"Unites incompatibles : {err.dim1 or 'sans unite'} et "
                           f"{err.dim2 or 'sans unite'}.") from None
    except pint.UndefinedUnitError as err:
        raise ErreurCalcul(f"Unite inconnue : {err.unit_names}.") from None
    except pint.OffsetUnitCalculusError:
        raise ErreurCalcul("Les temperatures en °C/°F ne se multiplient pas directement : "
                           "utilise des kelvins ou un ecart (delta_degC).") from None
    except ZeroDivisionError:
        raise ErreurCalcul("Division par zero.") from None
    except (ErreurCalcul, MemoryError, OverflowError):
        raise
    except Exception as err:
        raise ErreurCalcul(f"Expression illisible ({type(err).__name__}).") from None
    valeur = float(resultat.magnitude)
    if not math.isfinite(valeur):
        raise ErreurCalcul("Resultat infini ou indefini.")
    unite_txt = "" if resultat.dimensionless else f"{resultat.units:~P}"
    texte = formater_nombre(valeur) + (f" {unite_txt}" if unite_txt else "")
    return {"valeur": valeur, "unite": unite_txt, "texte": texte, "expression": e}


# ------------------------------------------------------------------ pont diviseur

SERIES = {
    "E12": (1.0, 1.2, 1.5, 1.8, 2.2, 2.7, 3.3, 3.9, 4.7, 5.6, 6.8, 8.2),
    "E24": (1.0, 1.1, 1.2, 1.3, 1.5, 1.6, 1.8, 2.0, 2.2, 2.4, 2.7, 3.0, 3.3, 3.6, 3.9, 4.3,
            4.7, 5.1, 5.6, 6.2, 6.8, 7.5, 8.2, 9.1),
}


def valeur_normalisee(r, serie="E24"):
    """Valeur de la serie la plus proche (ecart relatif) de r ohms."""
    if r <= 0:
        raise ErreurCalcul("Une resistance doit etre positive.")
    decade = 10 ** math.floor(math.log10(r))
    candidats = [v * d for d in (decade / 10, decade, decade * 10) for v in SERIES[serie]]
    return min(candidats, key=lambda v: abs(math.log(v / r)))


def pont_diviseur(vin, sorties, serie="E24", courant_max=0.005):
    """Chaine de resistances pour obtenir plusieurs tensions depuis vin (calcul exact).

    sorties : tensions voulues (V), dans n'importe quel ordre, toutes sous vin. Renvoie
    {"resistances": [(nom, ohms, de, vers)], "tensions": [(voulue, obtenue)],
    "courant": A, "total": ohms}. On essaie plusieurs resistances totales (courant de
    0,1 a courant_max) et on garde celle qui, arrondie a la serie, colle le mieux."""
    vin = float(vin)
    voulues = sorted({float(v) for v in sorties}, reverse=True)
    if vin <= 0 or not voulues or voulues[0] >= vin or voulues[-1] <= 0:
        raise ErreurCalcul("Il faut 0 < chaque sortie < tension d'entree.")
    noeuds = [vin] + voulues + [0.0]
    meilleur = None
    total = vin / courant_max
    while total <= vin / 0.0001:
        ideales = [total * (noeuds[i] - noeuds[i + 1]) / vin for i in range(len(noeuds) - 1)]
        reelles = [valeur_normalisee(r, serie) for r in ideales]
        somme = sum(reelles)
        obtenues = [vin * sum(reelles[i + 1:]) / somme for i in range(len(voulues))]
        ecart = max(abs(o - v) / v for o, v in zip(obtenues, voulues))
        if meilleur is None or ecart < meilleur[0] - 1e-9:
            meilleur = (ecart, reelles, obtenues, somme)
        total *= 1.05
    _ecart, reelles, obtenues, somme = meilleur
    noms = [f"{formater_nombre(v)} V" for v in noeuds[:-1]] + ["masse"]
    return {
        "resistances": [(f"R{i + 1}", r, noms[i], noms[i + 1]) for i, r in enumerate(reelles)],
        "tensions": list(zip(voulues, obtenues)),
        "courant": vin / somme, "total": somme, "serie": serie,
    }


def formater_ohms(r):
    for seuil, suffixe in ((1e6, " MΩ"), (1e3, " kΩ")):
        if r >= seuil:
            return formater_nombre(r / seuil) + suffixe
    return formater_nombre(r) + " Ω"


def texte_pont_diviseur(resultat):
    """Resume lisible (et consigne pour le dessin) d'un pont diviseur calcule."""
    lignes = [f"{nom} = {formater_ohms(r)} (entre {de} et {vers})"
              for nom, r, de, vers in resultat["resistances"]]
    lignes += [f"sortie {formater_nombre(v)} V : {formater_nombre(o)} V obtenus"
               for v, o in resultat["tensions"]]
    lignes.append(f"courant dans le pont : {formater_nombre(resultat['courant'] * 1000)} mA "
                  f"(serie {resultat['serie']})")
    return "\n".join(lignes)


def pont_dans_phrase(phrase):
    """(vin, sorties) si la phrase demande un pont diviseur avec des tensions, sinon None.
    La plus grande tension citee est l'entree, les autres les sorties."""
    texte = str(phrase or "").lower()
    if "diviseur" not in texte:
        return None
    nombres = [float(n.replace(",", ".")) for n in re.findall(
        r"(\d+(?:[.,]\d+)?)\s*(?:v\b|volts?\b|v\s*[ae]n|(?=\s*(?:et|,)\s*\d+(?:[.,]\d+)?\s*v))", texte)]
    # « 3.3 et 5v » : le premier nombre n'a pas d'unite, on le rattache au suivant
    nombres += [float(n.replace(",", ".")) for n in re.findall(r"(\d+(?:[.,]\d+)?)\s+et\s+\d+(?:[.,]\d+)?\s*v", texte)]
    tensions = sorted(set(nombres), reverse=True)
    if len(tensions) < 2:
        return None
    return tensions[0], tensions[1:]
