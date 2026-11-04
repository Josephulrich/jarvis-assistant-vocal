"""Pont KiCad : Jarvis concoit un vrai schema KiCad, entierement sur le PC.

Le modele decrit le circuit comme un ingenieur le fait : des composants (symboles des
bibliotheques KiCad installees) et des equipotentielles (« ce net relie U1.TRIG, R2.2 et
C1.1 »). Ce module :
  - cherche les symboles et lit leurs vraies broches dans les bibliotheques de KiCad ;
  - ecrit le fichier .kicad_sch au format officiel (symboles, fils, etiquettes de net,
    symboles d'alimentation, drapeaux d'alimentation, croix de non-connexion) ;
  - fait verifier le schema par KiCad lui-meme (ERC via kicad-cli) et exporter le SVG.
Chaque broche est reliee par un court fil et une etiquette de net : un style courant en
electronique, lisible et toujours electriquement exact (aucun fil ne croise un autre net).
Aucune donnee ne quitte le PC.
"""
import json
import math
import re
import shutil
import subprocess
import uuid
from pathlib import Path

from core.config import reglage

RACINE = Path(__file__).resolve().parent.parent
GRILLE = 2.54
TALON = 5.08                                  # fil entre la broche et son etiquette


class ErreurKicad(ValueError):
    """Conception invalide ou KiCad indisponible : message lisible par le modele."""


# ------------------------------------------------------------------ S-expressions

class Chaine(str):
    """Atome entre guillemets dans le fichier KiCad."""


def lire_sexpr(texte):
    jetons = re.findall(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()"]+', texte)
    pile, courant = [], []
    for j in jetons:
        if j == "(":
            pile.append(courant)
            courant = []
        elif j == ")":
            fini, courant = courant, pile.pop()
            courant.append(fini)
        elif j.startswith('"'):
            courant.append(Chaine(j[1:-1].replace('\\"', '"').replace("\\\\", "\\")))
        else:
            courant.append(j)
    return courant[0] if len(courant) == 1 else courant


def ecrire_sexpr(e, retrait=0):
    if isinstance(e, list):
        simples = all(not isinstance(x, list) for x in e)
        if simples:
            return "(" + " ".join(ecrire_sexpr(x) for x in e) + ")"
        tete = []
        for x in e:
            if isinstance(x, list):
                break
            tete.append(ecrire_sexpr(x))
        corps = [ecrire_sexpr(x, retrait + 1) for x in e[len(tete):]]
        pad = "\n" + "\t" * (retrait + 1)
        return "(" + " ".join(tete) + pad + pad.join(corps) + "\n" + "\t" * retrait + ")"
    if isinstance(e, Chaine):
        return '"' + e.replace("\\", "\\\\").replace('"', '\\"') + '"'
    if isinstance(e, float):
        return f"{e:.4f}".rstrip("0").rstrip(".")
    return str(e)


def _enfant(e, nom):
    return next((x for x in e if isinstance(x, list) and x and x[0] == nom), None)


def _enfants(e, nom):
    return [x for x in e if isinstance(x, list) and x and x[0] == nom]


def _uuid():
    return Chaine(str(uuid.uuid4()))


# ------------------------------------------------------------------ bibliotheques

def dossier_kicad():
    """Dossier d'installation de KiCad (config kicad.dossier, sinon emplacements usuels)."""
    candidats = [reglage("kicad.dossier", "") or "", r"D:\KiCad", r"C:\Program Files\KiCad\10.0",
                 r"C:\Program Files\KiCad\9.0", r"C:\Program Files\KiCad"]
    for c in candidats:
        if c and (Path(c) / "bin" / "kicad-cli.exe").is_file():
            return Path(c)
    cli = shutil.which("kicad-cli")
    return Path(cli).resolve().parent.parent if cli else None


def kicad_cli():
    d = dossier_kicad()
    return d / "bin" / "kicad-cli.exe" if d else None


def disponible():
    d = dossier_kicad()
    return bool(d and (d / "share" / "kicad" / "symbols").is_dir())


_INDEX = {}            # "Lib:Nom" -> (fichier, description)
_FICHIERS = {}         # fichier -> arbre S-expr


def _bibliotheques():
    return dossier_kicad() / "share" / "kicad" / "symbols"


def _indexer():
    if _INDEX:
        return _INDEX
    # Index garde sur le disque (22 s a reconstruire) tant que les bibliotheques ne changent pas.
    cache = RACINE / "logs" / "kicad_index.json"
    signature = str(max((f.stat().st_mtime for f in _bibliotheques().glob("*.kicad_sym")), default=0))
    try:
        donnees = json.loads(cache.read_text(encoding="utf-8"))
        if donnees.get("signature") == signature and donnees.get("dossier") == str(_bibliotheques()):
            _INDEX.update({k: (Path(f), d) for k, (f, d) in donnees["symboles"].items()})
            return _INDEX
    except (OSError, ValueError, KeyError):
        pass
    for fichier in sorted(_bibliotheques().glob("*.kicad_sym")):
        lib = fichier.stem
        texte = fichier.read_text(encoding="utf-8", errors="replace")
        for m in re.finditer(r'^\t\(symbol "([^"]+)"(.*?)(?=^\t\(symbol "|\Z)', texte, re.M | re.S):
            desc = re.search(r'\(property "Description" "((?:[^"\\]|\\.)*)"', m.group(2))
            mots = re.search(r'\(property "ki_keywords" "((?:[^"\\]|\\.)*)"', m.group(2))
            _INDEX[f"{lib}:{m.group(1)}"] = (fichier, " ".join(
                x.group(1) for x in (desc, mots) if x)[:200])
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"signature": signature, "dossier": str(_bibliotheques()),
                                     "symboles": {k: (str(f), d) for k, (f, d) in _INDEX.items()}}),
                         encoding="utf-8")
    except OSError:
        pass
    return _INDEX


# Les bibliotheques KiCad sont en anglais : vocabulaire francais courant traduit.
SYNONYMES = {
    "transformateur": "transformer", "photoresistance": "r_photo", "photo-resistance": "r_photo",
    "ldr": "r_photo", "polarise": "polarized", "polarisee": "polarized", "pont de diodes": "bridge", "redresseur": "bridge", "relais": "relay",
    "fusible": "fuse", "condensateur": "capacitor", "resistance": "resistor", "interrupteur": "switch",
    "bouton poussoir": "push", "bouton": "push", "moteur": "motor", "haut-parleur": "speaker",
    "haut parleur": "speaker", "quartz": "crystal", "bobine": "inductor", "inductance": "inductor",
    "pile": "battery", "batterie": "battery", "capteur": "sensor", "regulateur": "regulator",
    "amplificateur operationnel": "opamp", "aop": "opamp", "ampli op": "opamp", "potentiometre": "potentiometer",
    "thermistance": "thermistor", "triac": "triac", "thyristor": "thyristor", "optocoupleur": "optocoupler",
    "afficheur": "display", "connecteur": "conn", "varistance": "varistor", "zener": "zener",
}


def chercher_symboles(requete, maximum=15):
    """Symboles dont le nom ou la description contient tous les mots de la requete."""
    requete = str(requete or "").lower()
    for fr, en in sorted(SYNONYMES.items(), key=lambda kv: -len(kv[0])):
        requete = re.sub(r"(?<![a-z])" + re.escape(fr) + r"(?![a-z])", en, requete)
    mots = [m for m in re.split(r"\s+", requete) if m]
    if not mots:
        return []
    trouves = []
    for nom, (_f, desc) in _indexer().items():
        cible = (nom + " " + desc).lower()
        if all(m in cible for m in mots):
            score = (0 if any(m == nom.split(":")[1].lower() for m in mots) else 1,
                     0 if nom.split(":")[0] in ("Device", "power", "Timer") else 1, len(nom))
            trouves.append((score, nom, desc))
    return [(n, d) for _s, n, d in sorted(trouves)[:maximum]]


def _arbre(fichier):
    if fichier not in _FICHIERS:
        _FICHIERS[fichier] = lire_sexpr(fichier.read_text(encoding="utf-8", errors="replace"))
    return _FICHIERS[fichier]


def definition(lib_id):
    """Definition autonome d'un symbole (heritage « extends » resolu), nommee « Lib:Nom »."""
    if lib_id not in _indexer():
        proches = ", ".join(n for n, _d in chercher_symboles(lib_id.split(":")[-1], 5))
        raise ErreurKicad(f"Symbole « {lib_id} » introuvable dans KiCad. Proches : {proches or 'aucun'}.")
    fichier = _INDEX[lib_id][0]
    lib, nom = lib_id.split(":", 1)
    arbre = _arbre(fichier)
    symboles = {s[1]: s for s in _enfants(arbre, "symbol")}
    sym = symboles[nom]
    proprietes = _enfants(sym, "property")
    base = sym
    while _enfant(base, "extends"):
        base = symboles[_enfant(base, "extends")[1]]
    nom_base = base[1]
    copie = _recopier(base)
    copie[1] = Chaine(lib_id)
    if base is not sym:                               # proprietes de l'enfant, corps du parent
        copie = [x for x in copie if not (isinstance(x, list) and x and x[0] in ("property", "extends"))]
        copie[2:2] = [_recopier(p) for p in proprietes]
    for sous in _enfants(copie, "symbol"):
        sous[1] = Chaine(str(sous[1]).replace(nom_base + "_", nom + "_", 1))
    return copie


def _recopier(e):
    if isinstance(e, list):
        return [_recopier(x) for x in e]
    return Chaine(e) if isinstance(e, Chaine) else e


def broches(lib_id):
    """[{numero, nom, type, x, y, angle, unite}] : (x, y) = point de connexion (repere symbole)."""
    resultat = []
    for sous in _enfants(definition(lib_id), "symbol"):
        m = re.search(r"_(\d+)_(\d+)$", str(sous[1]))
        unite, style = (int(m.group(1)), int(m.group(2))) if m else (1, 1)
        if style == 2:                                 # variante De Morgan : ignoree
            continue
        for p in _enfants(sous, "pin"):
            at = _enfant(p, "at")
            resultat.append({"numero": str(_enfant(p, "number")[1]), "nom": str(_enfant(p, "name")[1]),
                             "type": str(p[1]), "x": float(at[1]), "y": float(at[2]),
                             "angle": float(at[3]) if len(at) > 3 else 0.0, "unite": unite})
    return resultat


# ------------------------------------------------------------------ conception -> fichier

_MASSES = {"gnd", "0v", "masse", "ground", "vss"}


def _est_alimentation(net):
    n = net.strip().lower()
    return n in _MASSES or bool(re.fullmatch(r"(\+|-)?\d+([.,]\d+)?v\d*|vcc|vdd|vee|v\+|v-|vbat|vin", n))


def _symbole_alimentation(net):
    n = net.strip()
    if n.lower() in _MASSES:
        return "power:GND", "GND"
    candidat = "power:" + n.replace(",", ".").upper().replace(".", "V") if re.fullmatch(r"\+\d+[.,]\d+V", n, re.I) else "power:" + n
    if candidat in _indexer():
        return candidat, n
    return "power:VCC", n                             # le net est donne par la valeur


def _resoudre_broche(ref_broche, composants):
    if "." not in ref_broche:
        raise ErreurKicad(f"« {ref_broche} » : ecris REFERENCE.BROCHE, ex. U1.TRIG ou R1.1.")
    ref, nom = ref_broche.split(".", 1)
    if ref not in composants:
        raise ErreurKicad(f"« {ref_broche} » : le composant {ref} n'est pas dans la liste.")
    pins = composants[ref]["broches"]
    propre = lambda t: re.sub(r"[~{}/ ]", "", t).lower()          # « ~{RST} » = « RST »
    trouvees = [p for p in pins if p["numero"] == nom] or [p for p in pins if propre(p["nom"]) == propre(nom)]
    if not trouvees:
        dispo = ", ".join(sorted({f"{p['numero']}={p['nom']}" for p in pins}))
        raise ErreurKicad(f"« {ref_broche} » : broche inconnue. Broches de {ref} : {dispo}.")
    return trouvees


def revue_de_conception(composants, connexions, net_de, non_connectees):
    """Ce que l'ERC ne voit pas quand une broche oubliee est marquee « non connectee » :
    broches oubliees, nets a une seule broche, composant court-circuite sur lui-meme.
    Leve ErreurKicad avec la liste complete, pour que le modele corrige tout d'un coup."""
    declarees = set()
    for rb in non_connectees:
        for p in _resoudre_broche(str(rb), composants):
            declarees.add((str(rb).split(".")[0], p["numero"], p["unite"]))
    problemes = []
    oubliees = []
    for ref, comp in composants.items():
        vues = set()
        for p in comp["broches"]:
            cle = (ref, p["numero"], p["unite"])
            if (p["numero"], p["unite"]) in vues or cle in net_de or cle in declarees:
                continue
            vues.add((p["numero"], p["unite"]))
            if p["type"] != "no_connect":
                oubliees.append(f"{ref}.{p['nom'] if p['nom'] not in ('~', '') else p['numero']}")
        nets = {net_de.get((ref, p["numero"], p["unite"])) for p in comp["broches"]}
        if len({p["numero"] for p in comp["broches"]}) == 2 and len(nets) == 1 and None not in nets:
            problemes.append(f"{ref} a ses deux broches sur le meme net ({nets.pop()}) : il est court-circuite")
    # Bon sens d'electronicien, au-dela de l'ERC :
    nets_signal = [n for n in connexions if not _est_alimentation(str(n))]
    deux_broches = all(len({p["numero"] for p in c["broches"]}) == 2 for c in composants.values())
    if len(composants) >= 3 and deux_broches and not nets_signal:
        problemes.append("tous les composants sont branches directement entre les rails "
                         "d'alimentation : aucun noeud de signal, le circuit ne ferait rien")
    for ref, comp in composants.items():
        if any(m in comp["lib_id"] for m in ("Transistor_BJT:", "Transistor_FET:", "Device:Q_")):
            par_net = {}
            for p in comp["broches"]:
                net = net_de.get((ref, p["numero"], p["unite"]))
                if net is not None:
                    par_net.setdefault(net, set()).add(p["nom"] or p["numero"])
            for net, noms in par_net.items():
                if len(noms) > 1:
                    problemes.append(f"{ref} a les broches {', '.join(sorted(noms))} sur le meme net ({net}) : "
                                     "un transistor ainsi branche ne commute rien")
    if oubliees:
        problemes.append("broches reliees a rien : " + ", ".join(oubliees)
                         + " (relie-les, ou liste-les dans non_connectees si c'est voulu)")
    for net, refs in connexions.items():
        # un rail d'alimentation est relie par son symbole : une seule broche suffit
        if len(refs or []) < 2 and not _est_alimentation(str(net)):
            problemes.append(f"le net {net} n'a qu'une broche ({', '.join(map(str, refs or []))}) : il ne relie rien")
    from core.revue_electrique import verifier
    problemes += verifier(composants, net_de, non_connectees)
    if problemes:
        raise ErreurKicad("Revue de conception : " + " ; ".join(problemes) + ".")


def _place(ix, iy, largeur, hauteur):
    return round(ix / GRILLE) * GRILLE, round(iy / GRILLE) * GRILLE


def _nb_broches(comp):
    return len({p["numero"] for p in comp["broches"]})


def _blocs(composants, connexions, net_de):
    """Blocs fonctionnels : chaque composant actif avec ce qui lui est relie, comme un
    ingenieur regroupe un regulateur et ses condensateurs. Les alimentations d'abord."""
    from core.revue_electrique import est_masse, est_positif, tension

    def nets(ref):
        return {net_de.get((ref, p["numero"], p["unite"])) for p in composants[ref]["broches"]} - {None}

    def rail(net):
        return est_masse(net) or est_positif(net) or tension(net) is not None

    actifs = [r for r in composants if _nb_broches(composants[r]) > 2]
    actifs.sort(key=lambda r: ("Regulator" not in composants[r]["lib_id"],
                               not composants[r]["lib_id"].startswith("Connector"), r))
    blocs = {r: [] for r in actifs} or {"": []}
    rattaches = {}
    restants = [r for r in composants if r not in actifs]
    for signal_seul in (True, False):          # d'abord les signaux, puis les rails (decouplage)
        change = True
        while change:
            change = False
            for ref in list(restants):
                voisins = {n for n in nets(ref) if not (signal_seul and rail(n))}
                cible = next((a for a in blocs if a and voisins & nets(a)), None) or next(
                    (rattaches[q] for q in rattaches if voisins & nets(q)), None)
                if cible:
                    blocs[cible].append(ref)
                    rattaches[ref] = cible
                    restants.remove(ref)
                    change = True
    if restants:
        blocs.setdefault("", []).extend(restants)
    return blocs


def _emprise(comp, u):
    """(demi-largeur, demi-hauteur) d'un symbole, broches, talons et etiquettes compris."""
    pins = [p for p in comp["broches"] if p["unite"] in (0, u)]
    grand = _nb_broches(comp) > 2
    return (max([abs(p["x"]) for p in pins] + [2.54]) + (TALON + 12.7 if grand else 10.16),
            max([abs(p["y"]) for p in pins] + [2.54]) + TALON + (5.08 if grand else 10.16))


def _placer_blocs(composants, connexions, net_de):
    """Range les blocs en lignes sur la feuille : l'actif, ses composants en dessous.
    Renvoie (positions, y de la derniere ligne, sa hauteur)."""
    largeur_page, bx, by, haut_ligne = 262.0, 25.4, 30.48, 0.0
    positions = {}
    for chef, membres in _blocs(composants, connexions, net_de).items():
        pieces = []                            # (ref, unite, demi_l, demi_h)
        for ref in ([chef] if chef else []) + membres:
            pins = composants[ref]["broches"]
            for u in sorted({p["unite"] for p in pins if p["unite"] > 0}) or [1]:
                pieces.append((ref, u, *_emprise(composants[ref], u)))
        tete = pieces[:1] if chef else []
        corps = pieces[len(tete):]
        colonnes = max(2, min(4, round(len(corps) ** 0.5 + 0.5)))
        largeur_corps = sum(2 * p[2] for p in corps[:colonnes])
        largeur = max(largeur_corps, 2 * tete[0][2] if tete else 0)
        rangs = [corps[i:i + colonnes] for i in range(0, len(corps), colonnes)]
        hauteur = (2 * tete[0][3] if tete else 0) + sum(2 * max(p[3] for p in rang) for rang in rangs)
        if bx + largeur > largeur_page and bx > 25.4:
            bx, by, haut_ligne = 25.4, by + haut_ligne + 7.62, 0.0
        cy = by
        if tete:
            ref, u, dl, dh = tete[0]
            positions[(ref, u)] = _place(bx + largeur / 2, cy + dh, 0, 0)
            cy += 2 * dh
        for rang in rangs:
            cx, dh_rang = bx, max(p[3] for p in rang)
            for ref, u, dl, _dh in rang:
                positions[(ref, u)] = _place(cx + dl, cy + dh_rang, 0, 0)
                cx += 2 * dl
            cy += 2 * dh_rang
        bx += largeur + 7.62
        haut_ligne = max(haut_ligne, hauteur)
    return positions, by, haut_ligne


def compiler(conception, dossier):
    """Ecrit le .kicad_sch d'une conception. Renvoie (chemin, infos)."""
    if not isinstance(conception, dict):
        raise ErreurKicad("La conception doit etre un objet {titre, composants, connexions}.")
    liste = conception.get("composants") or []
    connexions = conception.get("connexions") or conception.get("nets") or {}
    if not liste or not connexions:
        raise ErreurKicad("Il faut au moins des composants et des connexions (nets).")
    composants = {}
    for c in liste:
        ref, lib_id = str(c.get("ref", "")).strip(), str(c.get("symbole", "")).strip()
        if not ref or ":" not in lib_id:
            raise ErreurKicad(f"Composant mal decrit : {c}. Il faut ref et symbole « Lib:Nom ».")
        if ref in composants:
            raise ErreurKicad(f"Reference en double : {ref}.")
        composants[ref] = {"lib_id": lib_id, "valeur": str(c.get("valeur") or lib_id.split(":")[1]),
                           "broches": broches(lib_id), "definition": definition(lib_id)}
    net_de, doubles = {}, []
    for net, refs in connexions.items():
        for rb in refs or []:
            for p in _resoudre_broche(str(rb), composants):
                cle = (rb.split(".")[0], p["numero"], p["unite"])
                if cle in net_de and net_de[cle] != str(net):
                    doubles.append(f"{rb} est a la fois dans {net_de[cle]} et {net}")
                net_de[cle] = str(net)
    if doubles:
        # Une broche dans deux nets les court-circuite : presque toujours une erreur de cablage.
        raise ErreurKicad("Revue de conception : " + " ; ".join(dict.fromkeys(doubles))
                          + ". Une broche n'appartient qu'a UN net : si ces nets sont le meme "
                          "noeud, fusionne-les ; sinon corrige le cablage.")
    revue_de_conception(composants, connexions, net_de, conception.get("non_connectees") or [])

    racine = _uuid()
    elements, libs = [], {}
    positions, y, ligne = _placer_blocs(composants, connexions, net_de)
    if y + ligne > 190:
        papier = "A3" if y + ligne < 280 else "A2"
    else:
        papier = "A4"

    alimentations = set()
    # rails deja pilotes par une broche « sortie d'alimentation » (sortie de regulateur...) :
    # pas de drapeau d'alimentation, il entrerait en conflit avec elle
    pilotes = {net for (ref, numero, _u), net in net_de.items()
               if any(p["numero"] == numero and p["type"] == "power_out" for p in composants[ref]["broches"])}
    for (ref, u), (px, py) in positions.items():
        comp = composants[ref]
        libs[comp["lib_id"]] = comp["definition"]
        inst = ["symbol", ["lib_id", Chaine(comp["lib_id"])], ["at", px, py, 0], ["unit", u],
                ["exclude_from_sim", "no"], ["in_bom", "yes"], ["on_board", "yes"], ["dnp", "no"],
                ["uuid", _uuid()]]
        hauts = [p["y"] for p in comp["broches"] if p["unite"] in (0, u)] + [0]
        # reference et valeur a gauche des broches du haut et du bas (jamais sur un fil)
        dx = -max([abs(p["x"]) for p in comp["broches"]] + [2.54]) * 0.6
        for nom, valeur, dy, cache in (("Reference", ref, -max(hauts) - 1.27, False),
                                       ("Value", comp["valeur"], -min(hauts) + 1.27, False),
                                       ("Footprint", "", 0, True), ("Datasheet", "", 0, True)):
            prop = ["property", Chaine(nom), Chaine(valeur), ["at", round((px + dx) / 1.27) * 1.27, py + dy, 0],
                    ["effects", ["font", ["size", 1.27, 1.27]]] + ([["hide", "yes"]] if cache else [])]
            if nom in ("Reference", "Value") and len({p["numero"] for p in comp["broches"]}) <= 2:
                prop[3] = ["at", px + 3.81, py + (-1.27 if nom == "Reference" else 1.27), 0]
                prop[4] = ["effects", ["font", ["size", 1.27, 1.27]], ["justify", "left"]]
            inst.append(prop)
        for p in comp["broches"]:
            if p["unite"] in (0, u):
                inst.append(["pin", Chaine(p["numero"]), ["uuid", _uuid()]])
        inst.append(["instances", ["project", Chaine("jarvis"),
                                   ["path", Chaine(f"/{racine}"), ["reference", Chaine(ref)], ["unit", u]]]])
        elements.append(inst)
        # Chaque broche : un talon de fil puis une etiquette (ou un symbole d'alimentation).
        for p in comp["broches"]:
            if p["unite"] not in (0, u):
                continue
            bx, by = px + p["x"], py - p["y"]
            net = net_de.get((ref, p["numero"], p["unite"]))
            if net is None:                       # declaree non connectee (revue faite)
                if p["type"] != "no_connect":
                    elements.append(["no_connect", ["at", bx, by], ["uuid", _uuid()]])
                continue
            a = math.radians(p["angle"] + 180)
            ex, ey = round(bx + TALON * math.cos(a), 2), round(by - TALON * math.sin(a), 2)
            elements.append(["wire", ["pts", ["xy", bx, by], ["xy", ex, ey]],
                             ["stroke", ["width", 0], ["type", "default"]], ["uuid", _uuid()]])
            if _est_alimentation(net):
                lib_id, valeur = _symbole_alimentation(net)
                libs[lib_id] = definition(lib_id)
                masse = lib_id == "power:GND"
                rotation = {0: 90, 180: 270, 90: 0, 270: 180}[int(p["angle"] + 180) % 360] if not masse else \
                    {0: 270, 180: 90, 90: 180, 270: 0}[int(p["angle"] + 180) % 360]
                elements.append(_alim(lib_id, valeur, ex, ey, rotation, racine))
                alimentations.add((lib_id, valeur))
            else:
                angle = int(p["angle"] + 180) % 360
                justif = {0: "left", 180: "right", 90: "left", 270: "right"}[angle]
                elements.append(["label", Chaine(net), ["at", ex, ey, angle], ["fields_autoplaced", "yes"],
                                 ["effects", ["font", ["size", 1.27, 1.27]], ["justify", justif, "bottom"]],
                                 ["uuid", _uuid()]])
    # Drapeaux d'alimentation : chaque rail est declare « alimente » (sinon l'ERC proteste).
    fx = 25.4
    for lib_id, valeur in sorted(alimentations):
        if valeur in pilotes:
            continue
        libs["power:PWR_FLAG"] = definition("power:PWR_FLAG")
        elements.append(_alim(lib_id, valeur, fx, 20.32, 0, racine))
        elements.append(["wire", ["pts", ["xy", fx, 20.32], ["xy", fx, 15.24]],
                         ["stroke", ["width", 0], ["type", "default"]], ["uuid", _uuid()]])
        elements.append(_alim("power:PWR_FLAG", "PWR_FLAG", fx, 15.24, 0, racine, cache_ref=True))
        fx += 12.7

    titre = str(conception.get("titre") or "Schema Jarvis")[:80]
    fichier = ["kicad_sch", ["version", 20250114], ["generator", Chaine("jarvis")],
               ["generator_version", Chaine("10.0")], ["uuid", racine], ["paper", Chaine(papier)],
               ["title_block", ["title", Chaine(titre)], ["company", Chaine("Jarvis")]],
               ["lib_symbols"] + list(libs.values())] + elements + [
               ["sheet_instances", ["path", Chaine("/"), ["page", Chaine("1")]]],
               ["embedded_fonts", "no"]]
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    nom = re.sub(r"[^a-z0-9]+", "-", titre.lower()).strip("-")[:50] or "schema"
    chemin = dossier / f"{nom}.kicad_sch"
    chemin.write_text(ecrire_sexpr(fichier) + "\n", encoding="utf-8")
    # Cadre utile (pour recadrer l'export sur le circuit, pas sur la feuille vide)
    xs = [px for px, _py in positions.values()] + [25.4, fx]
    ys = [py for _px, py in positions.values()] + [10.16]
    cadre = (min(xs) - 22, min(ys) - 8, max(xs) + 32, y + ligne + 12)
    return chemin, {"composants": len(composants), "nets": len(connexions), "papier": papier,
                    "cadre": [round(v, 2) for v in cadre]}


_COMPTEUR_ALIM = [0]


def _alim(lib_id, valeur, x, y, rotation, racine, cache_ref=True):
    _COMPTEUR_ALIM[0] += 1
    ref = f"#PWR{_COMPTEUR_ALIM[0]:03d}" if lib_id != "power:PWR_FLAG" else f"#FLG{_COMPTEUR_ALIM[0]:03d}"
    return ["symbol", ["lib_id", Chaine(lib_id)], ["at", x, y, rotation], ["unit", 1],
            ["exclude_from_sim", "no"], ["in_bom", "no"], ["on_board", "yes"], ["dnp", "no"], ["uuid", _uuid()],
            ["property", Chaine("Reference"), Chaine(ref), ["at", x, y, 0],
             ["effects", ["font", ["size", 1.27, 1.27]], ["hide", "yes"]]],
            ["property", Chaine("Value"), Chaine(valeur), ["at", x, y - 3.81 if "GND" not in lib_id else y + 3.81, 0],
             ["effects", ["font", ["size", 1.27, 1.27]]] + ([["hide", "yes"]] if lib_id == "power:PWR_FLAG" else [])],
            ["pin", Chaine("1"), ["uuid", _uuid()]],
            ["instances", ["project", Chaine("jarvis"),
                           ["path", Chaine(f"/{racine}"), ["reference", Chaine(ref)], ["unit", 1]]]]]


# ------------------------------------------------------------------ verification et export

def _cli(*args, delai=90):
    cli = kicad_cli()
    if cli is None:
        raise ErreurKicad("KiCad (kicad-cli) est introuvable sur ce PC.")
    r = subprocess.run([str(cli), *map(str, args)], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=delai, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return r


def erc(chemin):
    """Verification electrique par KiCad : (erreurs, avertissements), messages lisibles."""
    rapport = Path(chemin).with_suffix(".erc.json")
    r = _cli("sch", "erc", "--format", "json", "--severity-all", "--output", rapport, chemin)
    if not rapport.is_file():
        raise ErreurKicad(f"KiCad n'a pas pu lire le schema : {(r.stderr or r.stdout).strip()[:400]}")
    donnees = json.loads(rapport.read_text(encoding="utf-8", errors="replace"))
    erreurs, avert = [], []
    for feuille in donnees.get("sheets", []):
        for v in feuille.get("violations", []):
            objets = "; ".join(i.get("description", "") for i in v.get("items", []))[:200]
            texte = f"{v.get('description', v.get('type', ''))} ({objets})"
            (erreurs if v.get("severity") == "error" else avert).append(texte)
    return erreurs, avert


def exporter_svg(chemin, dossier, cadre=None):
    """SVG du schema par KiCad ; recadre sur `cadre` (x0, y0, x1, y1 en mm) si fourni."""
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    r = _cli("sch", "export", "svg", "--exclude-drawing-sheet", "--output", dossier, chemin)
    svg = dossier / (Path(chemin).stem + ".svg")
    if not svg.is_file():
        raise ErreurKicad(f"Export SVG impossible : {(r.stderr or r.stdout).strip()[:300]}")
    if cadre:
        x0, y0, x1, y1 = (max(0.0, v) for v in cadre)
        texte = svg.read_text(encoding="utf-8")
        texte = re.sub(r'width="[\d.]+mm" height="[\d.]+mm"', f'width="{x1 - x0:.2f}mm" height="{y1 - y0:.2f}mm"', texte, 1)
        texte = re.sub(r'viewBox="[^"]*"', f'viewBox="{x0:.2f} {y0:.2f} {x1 - x0:.2f} {y1 - y0:.2f}"', texte, 1)
        svg.write_text(texte, encoding="utf-8")
    return svg


# ------------------------------------------------------------------ outils de l'agent ingenieur

DOSSIER_SORTIE = RACINE / "output" / "kicad"


def ouvrir(chemin):
    """Ouvre le schema dans l'editeur de KiCad, au premier plan. Renvoie False si impossible."""
    if not reglage("kicad.ouvrir", True) or not dossier_kicad():
        return False
    editeur = dossier_kicad() / "bin" / "eeschema.exe"
    if not editeur.is_file():
        return False
    subprocess.Popen([str(editeur), str(chemin)], close_fds=True)
    return True


def resume_vocal(dernier):
    """Compte rendu fidele (lu a voix haute) : titre, valeurs et calculs reels, jamais ceux
    qu'un modele aurait recites de memoire."""
    if not dernier:
        return ""
    morceaux = [str(dernier.get("titre") or "Schema").rstrip(".") + "."]
    if dernier.get("valeurs"):
        morceaux.append("Composants : " + dernier["valeurs"] + ".")
    if dernier.get("calculs"):
        morceaux.append(" ; ".join(dernier["calculs"]).replace("~", "environ ") + ".")
    return " ".join(morceaux)


class AtelierKicad:
    """Les outils KiCad presentes a l'agent ingenieur (meme interface qu'un serveur MCP :
    outils() et appeler()), executes ici meme, sur le PC."""

    def __init__(self, dossier=None):
        self.dossier = Path(dossier or DOSSIER_SORTIE)
        self.dernier = None                    # {"schema", "svg", "erreurs"} du dernier essai

    def outils(self, noms=None):
        from core.circuits import MONTAGES
        catalogue = " ; ".join(f"{nom} ({aide})" for nom, (_f, aide) in MONTAGES.items())
        definitions = [
            ("appliquer_montage", "A UTILISER EN PRIORITE si la demande correspond a un montage classique : "
             "cablage verifie et valeurs calculees exactement, schema compile et verifie par KiCad en un appel. "
             "Montages : " + catalogue + ".",
             {"montage": {"type": "string", "enum": sorted(MONTAGES)},
              "parametres": {"type": "object", "description": "Parametres du montage, ex. {\"frequence\": 1, \"vcc\": 9}."}},
             ["montage"]),
            ("chercher_symbole", "Cherche des symboles dans les bibliotheques KiCad installees "
             "(ex. 'NE555', 'LM317', 'resistor', 'LED', 'BC547', 'opamp dual'). Renvoie « Lib:Nom — description ».",
             {"requete": {"type": "string", "description": "Mots-cles."}}, ["requete"]),
            ("broches_symbole", "Liste les broches reelles d'un symbole : numero, nom, type electrique, unite.",
             {"symbole": {"type": "string", "description": "Identifiant « Lib:Nom », ex. Timer:NE555P."}}, ["symbole"]),
            ("calculer", "Calcule EXACTEMENT une expression avec unites (ex. '1.44 / ((1 kohm + 2 * 68 kohm) "
             "* 10 uF)' -> Hz ; '(9 V - 2 V) / 20 mA' -> ohm). Pour TOUTE valeur de composant : jamais de tete.",
             {"expression": {"type": "string"}, "unite": {"type": "string", "description": "Unite voulue (optionnel)."}},
             ["expression"]),
            ("compiler_schema", "Ecrit le schema KiCad, le fait verifier par KiCad (ERC) et exporte l'image. "
             "conception = {titre, composants: [{ref, symbole, valeur}], connexions: {NOM_DU_NET: "
             "['U1.TRIG', 'R2.2', ...]}}. Une broche s'ecrit REF.NUMERO ou REF.NOM. Les nets nommes GND, "
             "+5V, +9V, +12V, +3V3, VCC... deviennent des symboles d'alimentation. Chaque broche doit etre "
             "dans un net, ou listee dans non_connectees: ['U1.CONT'] si elle est volontairement libre. "
             "Renvoie les erreurs de la revue de conception et de l'ERC a corriger, ou le fichier produit.",
             {"conception": {"type": "object", "description": "La conception complete."}}, ["conception"]),
        ]
        return [{"type": "function", "function": {"name": n, "description": d,
                 "parameters": {"type": "object", "properties": p, "required": req}}}
                for n, d, p, req in definitions if noms is None or n in noms]

    def appeler(self, nom, arguments=None):
        arguments = arguments or {}
        try:
            if nom == "chercher_symbole":
                trouves = chercher_symboles(arguments.get("requete", ""))
                return "\n".join(f"{n} — {d[:90]}" for n, d in trouves) or "Aucun symbole : essaie d'autres mots."
            if nom == "appliquer_montage":
                from core.circuits import concevoir
                conception, details = concevoir(str(arguments.get("montage", "")), arguments.get("parametres") or {})
                rapport = self.appeler("compiler_schema", {"conception": conception})
                if self.dernier and rapport.startswith("OK"):
                    self.dernier["calculs"] = list(details)
                return rapport + " Calculs : " + " ; ".join(details) + "."
            if nom == "calculer":
                from core.calcul import calculer as calcul_exact
                res = calcul_exact(str(arguments.get("expression", "")), str(arguments.get("unite", "") or ""))
                return f"Resultat exact : {res['texte']}"
            if nom == "broches_symbole":
                # broche sans nom (alternatif d'un pont de diodes, borne d'une resistance) : « ~ »
                lignes = [f"{p['numero']} = {p['nom'] if p['nom'] not in ('', '~') else '~ (sans nom : alternatif ou borne passive)'}"
                          f" ({p['type']}, unite {p['unite'] or 'commune'})"
                          for p in broches(str(arguments.get("symbole", "")))]
                return "\n".join(dict.fromkeys(lignes))
            if nom == "compiler_schema":
                conception = arguments.get("conception")
                if isinstance(conception, str):
                    conception = json.loads(conception)
                chemin, infos = compiler(conception, self.dossier)
                erreurs, avertissements = erc(chemin)
                svg = exporter_svg(chemin, self.dossier, infos["cadre"])
                valeurs = ", ".join(f"{c['ref']} = {c.get('valeur') or c['symbole'].split(':')[1]}"
                                    for c in conception.get("composants", []))
                self.dernier = {"schema": chemin, "svg": svg, "erreurs": erreurs, "infos": infos,
                                "valeurs": valeurs, "titre": conception.get("titre", ""), "calculs": [],
                                "conception": conception}
                if erreurs:
                    return (f"Schema ecrit mais l'ERC de KiCad signale {len(erreurs)} erreur(s) a corriger :\n- "
                            + "\n- ".join(erreurs[:12]))
                suite = f" ({len(avertissements)} avertissement(s) mineurs)" if avertissements else ""
                return (f"OK : schema verifie par KiCad, 0 erreur ERC{suite}. Composants : {valeurs}. "
                        f"Fichier : {chemin} ; image : {svg}.")
            return f"Outil inconnu : {nom}."
        except (ErreurKicad, ValueError, KeyError, TypeError) as e:
            return f"ERREUR : {e}"
