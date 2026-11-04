"""Maquettes 3D d'objets a plusieurs composants (PCB, prothese, robot, appareil...).

Pour un objet complexe, demander du code CadQuery a un petit modele local produit trop
d'erreurs. Ici le modele fait ce qu'il sait faire : l'INGENIEUR. Il renvoie une
nomenclature JSON (composants reels, formes simples, dimensions et positions en mm),
et Jarvis construit lui-meme la geometrie avec un code fiable (generer_script).

Format attendu du modele (voir SYSTEME_ASSEMBLAGE) :

  {"nom": "...", "pieces": [
     {"nom": "Microcontroleur", "categorie": "electronique", "forme": "boite",
      "dimensions": {"longueur": 7, "largeur": 7, "hauteur": 1},
      "position": [x, y, z],            # centre de la FACE DU DESSOUS, en mm, Z vers le haut
      "rotation": [rx, ry, rz],         # degres, optionnel
      "trous": [{"diametre": 3.2, "x": 26, "y": 16}]}   # optionnel, verticaux, relatifs au centre
  ]}

Formes : boite (longueur, largeur, hauteur), cylindre (diametre, hauteur),
tube (diametre, epaisseur, hauteur), sphere (diametre), cone (diametre_bas,
diametre_haut, hauteur), ellipsoide (longueur, largeur, hauteur) et la visserie
ISO a filetage helicoidal reel : vis (diametre, longueur, pas [, diametre_mineur,
longueur_filetee] + "tete"), ecrou (diametre, pas [, epaisseur]), rondelle
(diametre_interieur, diametre_exterieur, epaisseur). Le code de la visserie
(docker/cad/visserie.py) est recopie dans le script, qui reste autonome.
"""
import json
import math
import re
from pathlib import Path

FORMES = {
    "boite": ("longueur", "largeur", "hauteur"),
    "boite_creuse": ("longueur", "largeur", "hauteur", "paroi"),
    "cylindre": ("diametre", "hauteur"),
    "tube": ("diametre", "epaisseur", "hauteur"),
    "sphere": ("diametre",),
    "cone": ("diametre_bas", "diametre_haut", "hauteur"),
    "ellipsoide": ("longueur", "largeur", "hauteur"),
    "vis": ("diametre", "longueur", "pas"),
    "ecrou": ("diametre", "pas"),
    "rondelle": ("diametre_interieur", "diametre_exterieur", "epaisseur"),
}
# Dimensions facultatives (sinon : valeurs ISO deduites du diametre et du pas).
OPTIONNELLES = {
    "vis": ("diametre_mineur", "longueur_filetee"),
    "ecrou": ("epaisseur", "diametre_mineur"),
}
VISSERIE = ("vis", "ecrou", "rondelle")
TETES = ("hexagonale", "cylindrique", "fraisee", "aucune")
# Formes rendues exactement (et non simplifiees) : la maquette n'est alors pas « conceptuelle ».
EXACTES = VISSERIE
SOURCE_VISSERIE = Path(__file__).resolve().parent.parent / "docker" / "cad" / "visserie.py"
CATEGORIES = ("structure", "electronique", "mecanique", "actionneur", "capteur",
              "alimentation", "connectique", "interface")
MAX_PIECES = 60

# Noms tolerés pour les formes et les dimensions (les petits modeles varient).
_SYNONYMES_FORME = {"boite_creuse": "boite_creuse", "boite creuse": "boite_creuse",
                    "boitier": "boite_creuse", "boîtier": "boite_creuse", "coque": "boite_creuse",
                    "box": "boite", "boîte": "boite", "cube": "boite", "parallelepipede": "boite",
                    "cylinder": "cylindre", "tube": "tube", "sphere": "sphere", "sphère": "sphere",
                    "cone": "cone", "cône": "cone", "boite": "boite", "cylindre": "cylindre",
                    "ellipsoide": "ellipsoide", "ellipsoïde": "ellipsoide", "ellipsoid": "ellipsoide",
                    "ovoide": "ellipsoide", "vis": "vis", "screw": "vis", "bolt": "vis",
                    "boulon": "vis", "ecrou": "ecrou", "écrou": "ecrou", "nut": "ecrou",
                    "rondelle": "rondelle", "washer": "rondelle"}
_SYNONYMES_DIM = {"length": "longueur", "width": "largeur", "height": "hauteur",
                  "diameter": "diametre", "diamètre": "diametre", "thickness": "epaisseur",
                  "épaisseur": "epaisseur", "epaisseur_paroi": "epaisseur",
                  "pitch": "pas", "diametre_nominal": "diametre", "diamètre_nominal": "diametre",
                  "diametre_inferieur": "diametre_mineur", "diametre_interieur_filet": "diametre_mineur",
                  "diametre_noyau": "diametre_mineur", "minor_diameter": "diametre_mineur",
                  "diamètre_mineur": "diametre_mineur", "diamètre_intérieur": "diametre_interieur",
                  "diamètre_extérieur": "diametre_exterieur"}

SYSTEME_ASSEMBLAGE = """Tu es un ingenieur concepteur (mecatronique, electronique, biomedical).
On te demande un objet ou un systeme technique. Tu en produis DIRECTEMENT la maquette 3D sous
forme de nomenclature JSON : pas d'explication, pas de question, pas d'avertissement.

Regles :
- Reponds UNIQUEMENT par un objet JSON {"nom": ..., "pieces": [...]}.
- Mets les composants REELS qu'un ingenieur mettrait, avec des dimensions realistes en
  millimetres. Un systeme (PCB, robot, prothese, helicoptere...) : 8 a 40 pieces. Une piece
  standard seule (« une vis M10 ») : cette seule piece ; un boulon = vis + ecrou + rondelle.
- Les caracteristiques donnees par l'utilisateur sont OBLIGATOIRES et exactes (diametre,
  pas, longueur, diametre mineur...) : recopie ses valeurs, n'en change aucune.
- CHAQUE element demande par l'utilisateur apparait comme piece(s) : « cinq doigts » =
  5 pieces « Doigt ... » (index, majeur...), « deux electrodes » = 2 pieces.
- N'invente rien d'inutile : pas de composant fantaisiste, pas de doublon sans raison, pas
  de visserie dans un systeme sauf si l'utilisateur la demande.
- Choisis la forme qui RESSEMBLE a la piece reelle :
  pale, helice, aile, lame, plaque = boite longue et FINE (ex. 600 x 40 x 3), jamais un
  cylindre ; poutre, bras, arbre, tube de queue, mat = cylindre ou tube ; fuselage,
  carenage, coque arrondie, paume = ellipsoide ; moteur, roue, moyeu = cylindre.
- Chaque piece : "nom" (precis et UNIQUE, ex. "Microcontroleur STM32F103 (LQFP48)"),
  "categorie" (structure, electronique, mecanique, actionneur, capteur, alimentation,
  connectique, interface), "forme", "dimensions", sa place, et si besoin "rotation", "trous".
- Formes et dimensions (mm) :
  boite {longueur (X), largeur (Y), hauteur (Z)} : PLEINE ;
  boite_creuse {longueur, largeur, hauteur, paroi} : ouverte en haut, parois et fond de « paroi »
  mm, pour tout boitier, coque ou bac ; ses "trous" deviennent des piliers de vissage ;
  cylindre {diametre, hauteur} ;
  tube {diametre, epaisseur, hauteur} ; sphere {diametre} ;
  cone {diametre_bas, diametre_haut, hauteur} ; ellipsoide {longueur, largeur, hauteur}.
- Visserie ISO (filetage helicoidal reel, pour toute vis, boulon, ecrou) :
  vis {diametre (nominal), longueur (sous tete), pas, diametre_mineur (facultatif),
  longueur_filetee (facultatif)} avec "tete": "hexagonale" | "cylindrique" | "fraisee" |
  "aucune" (tige filetee) ; ecrou {diametre, pas, epaisseur (facultatif)} ;
  rondelle {diametre_interieur, diametre_exterieur, epaisseur}. La tete d'une vis est en
  haut. Pas ISO : M3 0.5, M4 0.7, M5 0.8, M6 1, M8 1.25, M10 1.5, M12 1.75.
  Une vis fixe des pieces : mets les memes "trous" dans chaque piece traversee, et declare
  la vis "sur" la piece du dessus : Jarvis l'enfile dans le trou, tete en appui. Dans un
  taraudage, le trou fait environ 0,8 d ; en passage, M3 = 3.4, M4 = 4.5, M5 = 5.5, M6 = 6.6.
- PLACE LES PIECES PAR RELATION, Jarvis calcule les coordonnees :
  la premiere piece (corps, chassis, carte, fuselage) a "position": [0, 0, 0] ;
  chaque autre piece a "sur": {"piece": "<nom exact d'une piece PRECEDENTE>",
  "cote": "dessus" | "dessous" | "avant" | "arriere" | "gauche" | "droite" | "centre",
  "decalage": [dx, dy, dz]}  (decalage facultatif, en mm, pour la decentrer).
  avant = +X (le nez), arriere = -X, gauche = +Y, droite = -Y, dessus = +Z.
  "centre" = a l'interieur de l'autre piece (composant dans un boitier).
  Plusieurs composants sur la meme carte : donne-leur des decalages differents.
- "rotation" = [rx, ry, rz] en degres : la piece tourne sur elle-meme avant d'etre placee.
  Un cylindre/tube est vertical ; [0, 90, 0] le couche le long de X (poutre de queue,
  camera vers l'avant), [90, 0, 0] le long de Y (essieu). [0, 0, a] tourne a plat.
- "trous" (boite, cylindre) : percages verticaux [{"diametre", "x", "y"}], x et y relatifs
  au centre de la piece.

Exemple — « une carte electronique avec un microcontroleur, un port USB et 4 trous de
fixation » :
```json
{"nom": "Carte microcontroleur", "pieces": [
 {"nom": "Circuit imprime FR4 2 couches", "categorie": "structure", "forme": "boite",
  "dimensions": {"longueur": 60, "largeur": 40, "hauteur": 1.6}, "position": [0, 0, 0],
  "trous": [{"diametre": 3.2, "x": 26, "y": 16}, {"diametre": 3.2, "x": -26, "y": 16},
            {"diametre": 3.2, "x": 26, "y": -16}, {"diametre": 3.2, "x": -26, "y": -16}]},
 {"nom": "Microcontroleur STM32F103 (LQFP48)", "categorie": "electronique", "forme": "boite",
  "dimensions": {"longueur": 7, "largeur": 7, "hauteur": 1.4},
  "sur": {"piece": "Circuit imprime FR4 2 couches", "cote": "dessus"}},
 {"nom": "Connecteur USB-C", "categorie": "connectique", "forme": "boite",
  "dimensions": {"longueur": 7.5, "largeur": 9, "hauteur": 3.2},
  "sur": {"piece": "Circuit imprime FR4 2 couches", "cote": "dessus", "decalage": [-27, 0, 0]}},
 {"nom": "Quartz 8 MHz", "categorie": "electronique", "forme": "boite",
  "dimensions": {"longueur": 3.2, "largeur": 2.5, "hauteur": 0.8},
  "sur": {"piece": "Circuit imprime FR4 2 couches", "cote": "dessus", "decalage": [8, 4, 0]}},
 {"nom": "Regulateur 3,3 V (SOT-223)", "categorie": "alimentation", "forme": "boite",
  "dimensions": {"longueur": 6.5, "largeur": 3.5, "hauteur": 1.8},
  "sur": {"piece": "Circuit imprime FR4 2 couches", "cote": "dessus", "decalage": [-15, -10, 0]}},
 {"nom": "Condensateur electrolytique 100 uF", "categorie": "alimentation", "forme": "cylindre",
  "dimensions": {"diametre": 6.3, "hauteur": 7.7},
  "sur": {"piece": "Circuit imprime FR4 2 couches", "cote": "dessus", "decalage": [-15, 10, 0]}},
 {"nom": "LED d'etat 0805", "categorie": "interface", "forme": "boite",
  "dimensions": {"longueur": 2, "largeur": 1.25, "hauteur": 0.8},
  "sur": {"piece": "Circuit imprime FR4 2 couches", "cote": "dessus", "decalage": [20, -12, 0]}},
 {"nom": "Barrette 2x5 broches (SWD)", "categorie": "connectique", "forme": "boite",
  "dimensions": {"longueur": 12.7, "largeur": 5.1, "hauteur": 8.5},
  "sur": {"piece": "Circuit imprime FR4 2 couches", "cote": "dessus", "decalage": [18, 8, 0]}}
]}
```
Exemple — « une vis M8 de 30 mm, pas 1,25, tete cylindrique » :
```json
{"nom": "Vis CHC M8x30", "pieces": [
 {"nom": "Vis CHC M8x30 ISO 4762", "categorie": "mecanique", "forme": "vis",
  "dimensions": {"diametre": 8, "longueur": 30, "pas": 1.25}, "tete": "cylindrique",
  "position": [0, 0, 0]}
]}
```
Exemple — « un robot mobile a deux roues avec un bras » (relations, rotations, formes) :
```json
{"nom": "Robot mobile a bras", "pieces": [
 {"nom": "Chassis aluminium", "categorie": "structure", "forme": "boite",
  "dimensions": {"longueur": 220, "largeur": 160, "hauteur": 6}, "position": [0, 0, 0]},
 {"nom": "Roue motrice gauche", "categorie": "actionneur", "forme": "cylindre",
  "dimensions": {"diametre": 90, "hauteur": 25}, "rotation": [90, 0, 0],
  "sur": {"piece": "Chassis aluminium", "cote": "gauche", "decalage": [40, 0, 0]}},
 {"nom": "Roue motrice droite", "categorie": "actionneur", "forme": "cylindre",
  "dimensions": {"diametre": 90, "hauteur": 25}, "rotation": [90, 0, 0],
  "sur": {"piece": "Chassis aluminium", "cote": "droite", "decalage": [40, 0, 0]}},
 {"nom": "Roulette folle arriere", "categorie": "mecanique", "forme": "sphere",
  "dimensions": {"diametre": 30}, "sur": {"piece": "Chassis aluminium", "cote": "dessous",
  "decalage": [-90, 0, 0]}},
 {"nom": "Batterie LiPo 3S 2200 mAh", "categorie": "alimentation", "forme": "boite",
  "dimensions": {"longueur": 105, "largeur": 34, "hauteur": 24},
  "sur": {"piece": "Chassis aluminium", "cote": "dessous", "decalage": [20, 0, 0]}},
 {"nom": "Carte de commande", "categorie": "electronique", "forme": "boite",
  "dimensions": {"longueur": 70, "largeur": 55, "hauteur": 12},
  "sur": {"piece": "Chassis aluminium", "cote": "dessus", "decalage": [-60, 0, 0]}},
 {"nom": "Base tournante du bras", "categorie": "actionneur", "forme": "cylindre",
  "dimensions": {"diametre": 60, "hauteur": 30},
  "sur": {"piece": "Chassis aluminium", "cote": "dessus", "decalage": [50, 0, 0]}},
 {"nom": "Segment de bras 1", "categorie": "structure", "forme": "tube",
  "dimensions": {"diametre": 25, "epaisseur": 2, "hauteur": 140},
  "sur": {"piece": "Base tournante du bras", "cote": "dessus"}},
 {"nom": "Segment de bras 2", "categorie": "structure", "forme": "tube",
  "dimensions": {"diametre": 20, "epaisseur": 2, "hauteur": 110}, "rotation": [0, 90, 0],
  "sur": {"piece": "Segment de bras 1", "cote": "dessus"}},
 {"nom": "Pince", "categorie": "actionneur", "forme": "boite",
  "dimensions": {"longueur": 40, "largeur": 30, "hauteur": 20},
  "sur": {"piece": "Segment de bras 2", "cote": "avant"}},
 {"nom": "Camera frontale", "categorie": "capteur", "forme": "cylindre",
  "dimensions": {"diametre": 20, "hauteur": 18}, "rotation": [0, 90, 0],
  "sur": {"piece": "Chassis aluminium", "cote": "avant", "decalage": [0, 0, 15]}}
]}
```
Pour un objet tres different (prothese, helicoptere, machine...), garde ce format :
imagine l'objet reel, piece par piece, et attache chacune a sa voisine."""


def extraire_json(texte):
    """Objet JSON d'une reponse (bloc ```json``` sinon premier {...}). Leve ValueError."""
    texte = str(texte or "")
    blocs = re.findall(r"```(?:json)?\s*\n(.*?)```", texte, re.S | re.I)
    candidat = max(blocs, key=len) if blocs else texte
    debut, fin = candidat.find("{"), candidat.rfind("}")
    if debut < 0 or fin <= debut:
        raise ValueError("Aucun objet JSON trouve : reponds uniquement par le bloc ```json```.")
    brut = candidat[debut:fin + 1]
    brut = re.sub(r",\s*([}\]])", r"\1", brut)          # virgules finales tolerees
    try:
        return json.loads(brut)
    except json.JSONDecodeError as e:
        raise ValueError(f"JSON invalide ligne {e.lineno} colonne {e.colno} : {e.msg}.") from None


def _nombre(valeur, quoi, mini=None, maxi=None):
    try:
        n = float(valeur)
    except (TypeError, ValueError):
        raise ValueError(f"{quoi} doit etre un nombre (recu : {valeur!r}).") from None
    if n != n or (mini is not None and n < mini) or (maxi is not None and n > maxi):
        raise ValueError(f"{quoi} = {valeur} hors limites ({mini} a {maxi}).")
    return n


def _triplet(valeur, quoi, defaut=None):
    if valeur is None and defaut is not None:
        return list(defaut)
    if not isinstance(valeur, (list, tuple)) or len(valeur) != 3:
        raise ValueError(f"{quoi} doit etre une liste de 3 nombres [x, y, z].")
    return [_nombre(v, quoi, -5000, 5000) for v in valeur]


def valider(nomenclature):
    """Verifie et normalise la nomenclature. Leve ValueError avec un message precis,
    renvoye tel quel au modele pour qu'il corrige."""
    if isinstance(nomenclature, str):
        nomenclature = extraire_json(nomenclature)
    if not isinstance(nomenclature, dict) or not isinstance(nomenclature.get("pieces"), list):
        raise ValueError('Il faut un objet {"nom": ..., "pieces": [...]}.')
    pieces = nomenclature["pieces"]
    if not 1 <= len(pieces) <= MAX_PIECES:
        raise ValueError(f"Il faut entre 1 et {MAX_PIECES} pieces (recu : {len(pieces)}).")
    propres, noms = [], set()
    for i, p in enumerate(pieces, 1):
        if not isinstance(p, dict):
            raise ValueError(f"Piece {i} : ce doit etre un objet JSON.")
        nom = str(p.get("nom") or f"Piece {i}").strip()[:80]
        base, n = nom, 2
        while nom in noms:                       # noms uniques (exigence de l'assemblage STEP)
            nom, n = f"{base} {n}", n + 1
        noms.add(nom)
        forme = _SYNONYMES_FORME.get(str(p.get("forme", "")).strip().lower())
        if forme is None:
            raise ValueError(f"Piece « {nom} » : forme {p.get('forme')!r} inconnue. "
                             f"Formes possibles : {', '.join(FORMES)}.")
        dims_brutes = {_SYNONYMES_DIM.get(str(k).lower(), str(k).lower()): v
                       for k, v in (p.get("dimensions") or {}).items()}
        if forme == "boite_creuse":              # « epaisseur » designe ici la paroi
            dims_brutes.setdefault("paroi", dims_brutes.get("epaisseur"))
        dims = {}
        for cle in FORMES[forme]:
            if cle not in dims_brutes:
                raise ValueError(f"Piece « {nom} » ({forme}) : dimension « {cle} » manquante. "
                                 f"Attendu : {', '.join(FORMES[forme])}.")
            mini = 0.0 if cle == "diametre_haut" else 0.05
            dims[cle] = _nombre(dims_brutes[cle], f"Piece « {nom} » {cle}", mini, 3000)
        for cle in OPTIONNELLES.get(forme, ()):
            if dims_brutes.get(cle) not in (None, "", 0):
                dims[cle] = _nombre(dims_brutes[cle], f"Piece « {nom} » {cle}", 0.05, 3000)
        _verifier_visserie(nom, forme, dims)
        if forme == "tube" and dims["epaisseur"] * 2 >= dims["diametre"]:
            raise ValueError(f"Piece « {nom} » : epaisseur trop grande pour le diametre du tube.")
        if forme == "boite_creuse" and dims["paroi"] * 2 >= min(dims["longueur"], dims["largeur"]):
            raise ValueError(f"Piece « {nom} » : paroi trop epaisse pour la boite.")
        if forme == "cone" and dims["diametre_bas"] <= 0 and dims["diametre_haut"] <= 0:
            raise ValueError(f"Piece « {nom} » : un cone a besoin d'au moins un diametre non nul.")
        trous = []
        for t in (p.get("trous") or [])[:40]:
            if forme not in ("boite", "boite_creuse", "cylindre") or not isinstance(t, dict):
                continue
            trous.append({"diametre": _nombre(t.get("diametre"), f"Trou de « {nom} »", 0.1, 500),
                          "x": _nombre(t.get("x", 0), f"Trou de « {nom} » x", -3000, 3000),
                          "y": _nombre(t.get("y", 0), f"Trou de « {nom} » y", -3000, 3000)})
        categorie = str(p.get("categorie") or ("mecanique" if forme in VISSERIE else "structure"))
        categorie = categorie.strip().lower()
        propre = {
            "nom": nom,
            "categorie": categorie if categorie in CATEGORIES else "structure",
            "forme": forme,
            "dimensions": dims,
            "position": _triplet(p.get("position"), f"Piece « {nom} » position", (0, 0, 0)),
            "rotation": _triplet(p.get("rotation"), f"Piece « {nom} » rotation", (0, 0, 0)),
            "trous": trous,
        }
        sur = p.get("sur") or p.get("attache")
        if isinstance(sur, str):
            sur = {"piece": sur}
        if isinstance(sur, dict) and sur.get("piece"):
            propre["sur"] = _relation(nom, sur, propres)
        if forme == "vis":
            tete = str(p.get("tete") or "hexagonale").strip().lower()
            tete = {"h": "hexagonale", "hexagonal": "hexagonale", "hex": "hexagonale",
                    "chc": "cylindrique", "btr": "cylindrique", "fraise": "fraisee",
                    "fraisée": "fraisee", "sans": "aucune", "tige": "aucune"}.get(tete, tete)
            propre["tete"] = tete if tete in TETES else "hexagonale"
        propres.append(propre)
    _resoudre_positions(propres)
    return {"nom": str(nomenclature.get("nom") or "Assemblage").strip()[:120], "pieces": propres}


# ------------------------------------------------------------------ placement par relations

COTES = ("dessus", "dessous", "avant", "arriere", "gauche", "droite", "centre")
_SYNONYMES_COTE = {
    "haut": "dessus", "sur": "dessus", "au dessus": "dessus", "top": "dessus",
    "bas": "dessous", "sous": "dessous", "en dessous": "dessous", "bottom": "dessous",
    "devant": "avant", "nez": "avant", "front": "avant", "derriere": "arriere",
    "queue": "arriere", "back": "arriere", "left": "gauche", "right": "droite",
    "dans": "centre", "interieur": "centre", "inside": "centre", "milieu": "centre",
}


def _cle(texte):
    from core.util import sans_accents
    return " ".join(re.sub(r"[^a-z0-9]+", " ", sans_accents(str(texte).lower())).split())


def _relation(nom, sur, precedentes):
    """Normalise {"piece", "cote", "decalage"} ; la piece visee doit etre deja definie."""
    voulu = _cle(sur.get("piece"))
    cible = next((q for q in precedentes if _cle(q["nom"]) == voulu), None)
    if cible is None:                            # tolerance : nom abrege ou complete
        proches = [q for q in precedentes if voulu and (voulu in _cle(q["nom"]) or _cle(q["nom"]) in voulu)]
        cible = proches[0] if len(proches) == 1 else None
    if cible is None:
        deja = ", ".join(f"« {q['nom']} »" for q in precedentes[:30]) or "aucune"
        raise ValueError(f"Piece « {nom} » : « sur » vise « {sur.get('piece')} », qui n'est pas une "
                         f"piece PRECEDENTE (pieces deja definies : {deja}). Mets la piece support "
                         "avant, et recopie son nom exact.")
    cote = _cle(sur.get("cote") or "dessus")
    cote = _SYNONYMES_COTE.get(cote, cote)
    if cote not in COTES:
        raise ValueError(f"Piece « {nom} » : cote {sur.get('cote')!r} inconnu. "
                         f"Cotes possibles : {', '.join(COTES)}.")
    return {"piece": cible["nom"], "cote": cote,
            "decalage": _triplet(sur.get("decalage"), f"Piece « {nom} » decalage", (0, 0, 0))}


def _tourner(point, rotation):
    """Applique les rotations X puis Y puis Z (degres), dans l'ordre du script CadQuery."""
    x, y, z = point
    rx, ry, rz = (math.radians(a) for a in rotation)
    y, z = y * math.cos(rx) - z * math.sin(rx), y * math.sin(rx) + z * math.cos(rx)
    x, z = x * math.cos(ry) + z * math.sin(ry), -x * math.sin(ry) + z * math.cos(ry)
    x, y = x * math.cos(rz) - y * math.sin(rz), x * math.sin(rz) + y * math.cos(rz)
    return x, y, z


def boite_locale(p):
    """Boite englobante (x0, x1, y0, y1, z0, z1) de la piece tournee, relative a sa position."""
    lx, ly, h = _encombrement(p)
    coins = [_tourner((sx * lx / 2, sy * ly / 2, z), p["rotation"])
             for sx in (-1, 1) for sy in (-1, 1) for z in (0, h)]
    return tuple(f(c[i] for c in coins) for i in range(3) for f in (min, max))


def boite_monde(p):
    x0, x1, y0, y1, z0, z1 = boite_locale(p)
    x, y, z = p["position"]
    return x + x0, x + x1, y + y0, y + y1, z + z0, z + z1


def _resoudre_positions(pieces):
    """Calcule la position des pieces attachees (« sur ») a partir de leur support,
    dans l'ordre de la liste (un support est toujours defini avant)."""
    par_nom = {}
    for p in pieces:
        sur = p.get("sur")
        if sur and sur["piece"] in par_nom:
            P = boite_monde(par_nom[sur["piece"]])
            c = boite_locale(p)
            centre = [(P[0] + P[1]) / 2 - (c[0] + c[1]) / 2,
                      (P[2] + P[3]) / 2 - (c[2] + c[3]) / 2,
                      (P[4] + P[5]) / 2 - (c[4] + c[5]) / 2]
            cote = sur["cote"]
            if cote == "dessus":
                centre[2] = P[5] - c[4]
            elif cote == "dessous":
                centre[2] = P[4] - c[5]
            elif cote == "avant":
                centre[0] = P[1] - c[0]
            elif cote == "arriere":
                centre[0] = P[0] - c[1]
            elif cote == "gauche":
                centre[1] = P[3] - c[2]
            elif cote == "droite":
                centre[1] = P[2] - c[3]
            p["position"] = [round(v + d, 3) for v, d in zip(centre, sur["decalage"])]
        par_nom[p["nom"]] = p


def _verifier_visserie(nom, forme, d):
    """Coherence d'un filetage, avec un message que le modele sait corriger."""
    if forme in ("vis", "ecrou"):
        if not 0.2 <= d["pas"] <= min(8.0, d["diametre"] / 2):
            raise ValueError(f"Piece « {nom} » : pas {d['pas']:g} mm incoherent pour un diametre "
                             f"de {d['diametre']:g} mm (M10 = 1.5, M6 = 1).")
        mineur = d.get("diametre_mineur")
        if mineur is not None and not d["diametre"] - 1.5 * d["pas"] <= mineur < d["diametre"]:
            raise ValueError(f"Piece « {nom} » : diametre mineur {mineur:g} mm incoherent "
                             f"(entre {d['diametre'] - 1.5 * d['pas']:g} et {d['diametre']:g} mm).")
    if forme == "vis" and d["longueur"] < 2 * d["pas"]:
        raise ValueError(f"Piece « {nom} » : vis trop courte pour son pas.")
    if forme == "rondelle" and d["diametre_interieur"] >= d["diametre_exterieur"]:
        raise ValueError(f"Piece « {nom} » : diametre interieur >= diametre exterieur.")


# ------------------------------------------------------------------ placement automatique

def _encombrement(p):
    """(longueur X, largeur Y, hauteur Z) d'une piece non tournee."""
    d = p["dimensions"]
    if p["forme"] in ("boite", "boite_creuse"):
        return d["longueur"], d["largeur"], d["hauteur"]
    if p["forme"] == "sphere":
        return d["diametre"], d["diametre"], d["diametre"]
    if p["forme"] == "ellipsoide":
        return d["longueur"], d["largeur"], d["hauteur"]
    if p["forme"] == "vis":
        tete = {"hexagonale": (1.85, 0.65), "cylindrique": (1.5, 1.0), "fraisee": (2.0, 0.0),
                "aucune": (1.0, 0.0)}[p.get("tete", "hexagonale")]
        return d["diametre"] * tete[0], d["diametre"] * tete[0], d["longueur"] + d["diametre"] * tete[1]
    if p["forme"] == "ecrou":
        return 1.85 * d["diametre"], 1.85 * d["diametre"], d.get("epaisseur") or 0.8 * d["diametre"]
    if p["forme"] == "rondelle":
        return d["diametre_exterieur"], d["diametre_exterieur"], d["epaisseur"]
    diametre = max(d.get("diametre", 0), d.get("diametre_bas", 0), d.get("diametre_haut", 0))
    return diametre, diametre, d["hauteur"]


def _rect(p, x=None, y=None):
    lx, ly, h = _encombrement(p)
    x = p["position"][0] if x is None else x
    y = p["position"][1] if y is None else y
    z = p["position"][2]
    return (x - lx / 2, x + lx / 2, y - ly / 2, y + ly / 2, z, z + h)


def _contient(a, b):
    """Vrai si la boite a enveloppe entierement la boite b (boitier, emboiture...).
    Un vrai boitier descend plus bas que son contenu ; deux composants poses sur le
    meme support (meme base) ne s'enveloppent jamais, meme si l'un est plus grand."""
    return a[0] <= b[0] and b[1] <= a[1] and a[2] <= b[2] and b[3] <= a[3] \
        and a[4] < b[4] - 0.05 and b[5] <= a[5]


def _chevauche(a, b, marge=0.0):
    """Vrai si deux boites englobantes se chevauchent (en XY ET en Z). Une piece
    entierement contenue dans l'autre n'est PAS un chevauchement : c'est un boitier
    et son contenu, voulus ainsi."""
    if _contient(a, b) or _contient(b, a):
        return False
    return (a[0] < b[1] + marge and b[0] < a[1] + marge and a[2] < b[3] + marge
            and b[2] < a[3] + marge and a[4] < b[5] - 0.05 and b[4] < a[5] - 0.05)


def placer(nomenclature):
    """Repare les chevauchements que les petits modeles produisent (plusieurs composants
    poses au meme point) : chaque piece en collision est deplacee vers l'emplacement
    libre le plus proche de sa position voulue, sur le support ou elle est posee.
    Renvoie (nomenclature corrigee, [descriptions des deplacements])."""
    pieces = [dict(p, position=list(p["position"])) for p in nomenclature["pieces"]]
    places, ajustements = [], []
    for p in pieces:
        # Piece tournee (empreinte inconnue) ou visserie (une vis TRAVERSE volontairement
        # rondelle, ecrou et pieces serrees) : ni deplacee ni bloquante.
        if any(p["rotation"]) or p["forme"] in VISSERIE:
            continue
        rect = _rect(p)
        gene = next((q for q in places if _chevauche(rect, _rect(q))), None)
        if gene is not None:
            nouvelle = _place_libre(p, places)
            if nouvelle is not None:
                ancienne = p["position"][:2]
                p["position"][0], p["position"][1] = nouvelle
                dx, dy = nouvelle[0] - ancienne[0], nouvelle[1] - ancienne[1]
                if p.get("sur"):                 # garde dans la relation : survit a valider()
                    d = p["sur"]["decalage"]
                    p["sur"] = dict(p["sur"], decalage=[round(d[0] + dx, 3), round(d[1] + dy, 3), d[2]])
                _deplacer_dependants(pieces, p["nom"], dx, dy)
                ajustements.append(f"« {p['nom']} » deplace de ({ancienne[0]:g}, {ancienne[1]:g}) a "
                                   f"({nouvelle[0]:g}, {nouvelle[1]:g}) : il chevauchait « {gene['nom']} »")
        places.append(p)
    return dict(nomenclature, pieces=pieces), ajustements


def _deplacer_dependants(pieces, nom, dx, dy):
    """Ce qui est attache (directement ou non) a une piece deplacee la suit."""
    suivis = {nom}
    for q in pieces:
        if (q.get("sur") or {}).get("piece") in suivis:
            q["position"][0] += dx
            q["position"][1] += dy
            suivis.add(q["nom"])


def _place_libre(p, places):
    """Centre (x, y) libre le plus proche de la position voulue, ou None."""
    lx, ly, _ = _encombrement(p)
    x0, y0, z = p["position"]
    # Support : la plus grande piece deja placee dont le dessus est a la base de p.
    supports = [q for q in places if abs(_rect(q)[5] - z) < 0.3]
    support = max(supports, key=lambda q: _encombrement(q)[0] * _encombrement(q)[1], default=None)
    if support is not None:
        sx0, sx1, sy0, sy1 = _rect(support)[:4]
        zone = (sx0 + lx / 2 + 0.5, sx1 - lx / 2 - 0.5, sy0 + ly / 2 + 0.5, sy1 - ly / 2 - 0.5)
        if zone[0] > zone[1] or zone[2] > zone[3]:
            zone = None                         # trop grand pour le support : a cote
    else:
        zone = None
    if zone is None:
        etendue = max(lx, ly) * 4 + 20
        zone = (x0 - etendue, x0 + etendue, y0 - etendue, y0 + etendue)
    pas = max(0.5, min(lx, ly) / 2, max(zone[1] - zone[0], zone[3] - zone[2]) / 40)
    candidats = []
    x = zone[0]
    while x <= zone[1] + 1e-9:
        y = zone[2]
        while y <= zone[3] + 1e-9:
            candidats.append((round(x, 2), round(y, 2)))
            y += pas
        x += pas
    candidats.sort(key=lambda c: (c[0] - x0) ** 2 + (c[1] - y0) ** 2)
    for cx, cy in candidats:
        rect = _rect(p, cx, cy)
        if not any(_chevauche(rect, _rect(q), marge=0.5) for q in places):
            return cx, cy
    return None


def _code_piece(p):
    """Lignes CadQuery construisant une piece (valeurs numeriques deja verifiees)."""
    d = p["dimensions"]
    f = p["forme"]
    if f == "boite_creuse":
        base = (f'cq.Workplane("XY").box({d["longueur"]!r}, {d["largeur"]!r}, {d["hauteur"]!r}, '
                f'centered=(True, True, False)).faces(">Z").shell({-d["paroi"]!r})')
    elif f == "boite":
        base = f'cq.Workplane("XY").box({d["longueur"]!r}, {d["largeur"]!r}, {d["hauteur"]!r}, centered=(True, True, False))'
    elif f == "cylindre":
        base = f'cq.Workplane("XY").circle({d["diametre"] / 2!r}).extrude({d["hauteur"]!r})'
    elif f == "tube":
        base = (f'cq.Workplane("XY").circle({d["diametre"] / 2!r})'
                f'.circle({d["diametre"] / 2 - d["epaisseur"]!r}).extrude({d["hauteur"]!r})')
    elif f == "sphere":
        base = f'cq.Workplane("XY").sphere({d["diametre"] / 2!r}).translate((0, 0, {d["diametre"] / 2!r}))'
    elif f == "ellipsoide":
        echelle = f'[[{d["longueur"] / 2!r}, 0, 0, 0], [0, {d["largeur"] / 2!r}, 0, 0], [0, 0, {d["hauteur"] / 2!r}, {d["hauteur"] / 2!r}]]'
        base = f'cq.Workplane("XY").add(cq.Solid.makeSphere(1.0, angleDegrees1=-90).transformGeometry(cq.Matrix({echelle})))'
    elif f == "vis":
        options = "".join(f", {cle}={d[cle]!r}" for cle in OPTIONNELLES["vis"] if cle in d)
        base = f'vis({d["diametre"]!r}, {d["longueur"]!r}, {d["pas"]!r}, tete={p.get("tete", "hexagonale")!r}{options})'
    elif f == "ecrou":
        options = "".join(f", {cle}={d[cle]!r}" for cle in OPTIONNELLES["ecrou"] if cle in d)
        base = f'ecrou({d["diametre"]!r}, {d["pas"]!r}{options})'
    elif f == "rondelle":
        base = f'rondelle({d["diametre_interieur"]!r}, {d["diametre_exterieur"]!r}, {d["epaisseur"]!r})'
    else:
        base = (f'cq.Workplane("XY").add(cq.Solid.makeCone({d["diametre_bas"] / 2!r}, '
                f'{d["diametre_haut"] / 2!r}, {d["hauteur"]!r}))')
    lignes = [f"forme = {base}"]
    if f == "boite_creuse":
        lignes += _code_piliers(p)
    elif p["trous"]:
        points = [(t["x"], t["y"]) for t in p["trous"]]
        lignes += [
            "try:",
            f'    forme = forme.faces(">Z").workplane(centerOption="ProjectedOrigin")'
            f'.pushPoints({points!r}).hole({p["trous"][0]["diametre"]!r})',
            "except Exception as e:",
            f'    avertissements.append({"Trous ignores sur " + p["nom"]!r} + " : " + str(e)[:80])',
        ] if len({t["diametre"] for t in p["trous"]}) == 1 else [
            "try:",
            *[f'    forme = forme.faces(">Z").workplane(centerOption="ProjectedOrigin")'
              f'.pushPoints([({t["x"]!r}, {t["y"]!r})]).hole({t["diametre"]!r})' for t in p["trous"]],
            "except Exception as e:",
            f'    avertissements.append({"Trous ignores sur " + p["nom"]!r} + " : " + str(e)[:80])',
        ]
    rx, ry, rz = p["rotation"]
    for axe, angle in (("(1, 0, 0)", rx), ("(0, 1, 0)", ry), ("(0, 0, 1)", rz)):
        if angle:
            lignes.append(f"forme = forme.rotate((0, 0, 0), {axe}, {angle!r})")
    x, y, z = p["position"]
    lignes.append(f"forme = forme.translate(({x!r}, {y!r}, {z!r}))")
    lignes.append(f'assemblage.append({{"nom": {p["nom"]!r}, "categorie": {p["categorie"]!r}, '
                  f'"forme": forme, "visserie": {p["forme"] in VISSERIE!r}}})')
    return lignes


def _code_piliers(p):
    """Un pilier plein par trou : on ne visse pas dans le vide d'un boitier. Le trou est
    borgne, il s'arrete au fond, et le pilier ne depasse jamais des parois."""
    if not p["trous"]:
        return []
    d = p["dimensions"]
    trous = [(t["x"], t["y"], t["diametre"]) for t in p["trous"]]
    return [
        f"for x, y, diametre in {trous!r}:",
        f'    pilier = cq.Workplane("XY").workplane(offset={d["paroi"]!r}).center(x, y)'
        f'.circle(diametre / 2 + 1.5).extrude({d["hauteur"] - d["paroi"]!r})',
        "    forme = forme.union(pilier)",
        f'forme = forme.intersect(cq.Workplane("XY").box({d["longueur"]!r}, {d["largeur"]!r}, '
        f'{d["hauteur"]!r}, centered=(True, True, False)))',
        f"for x, y, diametre in {trous!r}:",
        f'    forme = forme.cut(cq.Workplane("XY").workplane(offset={d["paroi"]!r}).center(x, y)'
        f'.circle(diametre / 2).extrude({d["hauteur"]!r}))',
    ]


def _trous_monde(pieces):
    """[(x, y, diametre, piece)] de tous les percages verticaux, en coordonnees absolues."""
    return [(p["position"][0] + t["x"], p["position"][1] + t["y"], t["diametre"], p)
            for p in pieces if p["forme"] not in VISSERIE and not any(p["rotation"])
            for t in p["trous"]]


def visser(nomenclature):
    """Enfile chaque vis dans le trou le plus proche, tete en appui sur la piece du dessus.
    Un modele pose les vis SUR une piece : elles flotteraient au-dessus du couvercle.
    Renvoie (nomenclature, [descriptions])."""
    pieces = [dict(p) for p in nomenclature["pieces"]]
    trous, pris, ajustements = _trous_monde(pieces), set(), []
    for v in pieces:
        if v["forme"] != "vis" or any(v["rotation"]) or not v.get("sur"):
            continue
        x, y = v["position"][:2]
        libres = [t for t in trous if (round(t[0], 1), round(t[1], 1)) not in pris]
        if not libres:
            continue
        cible = min(libres, key=lambda t: (t[0] - x) ** 2 + (t[1] - y) ** 2)
        pile = [t[3] for t in trous if abs(t[0] - cible[0]) < 0.5 and abs(t[1] - cible[1]) < 0.5]
        ordre = [q["nom"] for q in pieces]
        pile = [q for q in pile if ordre.index(q["nom"]) < ordre.index(v["nom"])]
        if not pile:
            continue
        pris.add((round(cible[0], 1), round(cible[1], 1)))
        appui = max(pile, key=lambda q: q["position"][2] + _encombrement(q)[2])
        longueur = v["dimensions"]["longueur"]
        v["sur"] = {"piece": appui["nom"], "cote": "dessus",
                    "decalage": [round(cible[0] - appui["position"][0], 3),
                                 round(cible[1] - appui["position"][1], 3), -longueur]}
        ajustements.append(f"« {v['nom']} » enfilee dans le trou ({cible[0]:g}, {cible[1]:g}), "
                           f"tete sur « {appui['nom']} »")
    _resoudre_positions(pieces)
    return dict(nomenclature, pieces=pieces), ajustements


def controler(nomenclature):
    """Defauts de montage, en clair : vis qui flotte, traverse de la matiere pleine ou ne
    repose sur rien, pieces qui se chevauchent."""
    pieces = nomenclature["pieces"]
    solides = [p for p in pieces if p["forme"] not in VISSERIE and not any(p["rotation"])]
    trous = _trous_monde(pieces)
    defauts = []
    for v in pieces:
        if v["forme"] != "vis" or any(v["rotation"]):
            continue
        x, y, z = v["position"]
        fin, d = z + v["dimensions"]["longueur"], v["dimensions"]["diametre"]
        traverses = [q for q in solides if _rect(q)[0] <= x <= _rect(q)[1]
                     and _rect(q)[2] <= y <= _rect(q)[3] and z < _rect(q)[5] and fin > _rect(q)[4]]
        if not traverses:
            defauts.append(f"« {v['nom']} » ne traverse aucune piece : elle flotte.")
        for q in traverses:
            if not any(t[3] is q and abs(t[0] - x) < 0.6 and abs(t[1] - y) < 0.6
                       and t[2] >= 0.75 * d for t in trous):
                defauts.append(f"« {v['nom']} » traverse « {q['nom']} » sans trou.")
        if not any(abs(_rect(q)[5] - fin) < 0.06 for q in traverses):
            defauts.append(f"La tete de « {v['nom']} » ne repose sur aucune piece.")
    for i, a in enumerate(solides):
        for b in solides[i + 1:]:
            if _chevauche(_rect(a), _rect(b)):
                defauts.append(f"« {a['nom']} » et « {b['nom']} » se chevauchent.")
    return defauts


def generer_script(nomenclature, ajustements=()):
    """Script CadQuery deterministe (execute dans le conteneur, comme les autres).
    `ajustements` (deplacements faits par placer()) sont repris dans les avertissements."""
    n = valider(nomenclature)               # idempotent : sans effet sur une liste deja propre
    lignes = [f"# Maquette : {n['nom']} — genere par Jarvis depuis une nomenclature"]
    if any(p["forme"] in VISSERIE for p in n["pieces"]):
        lignes += ["", SOURCE_VISSERIE.read_text(encoding="utf-8").rstrip()]
    lignes += ["", "assemblage = []", f"avertissements = {list(ajustements)!r}", ""]
    for p in n["pieces"]:
        lignes.append(f"# {p['nom']} ({p['categorie']}, {p['forme']})")
        lignes += _code_piece(p)
        lignes.append("")
    return "\n".join(lignes) + "\n"


def texte_pour_modification(nomenclature):
    """Nomenclature courante, a renvoyer au modele avec une demande de modification."""
    return json.dumps(nomenclature, ensure_ascii=False, indent=1)


MOTS_ASSEMBLAGE = (
    "pcb", "circuit imprime", "carte electronique", "carte mere", "prothese", "orthese",
    "exosquelette", "robot", "bras robotique", "main robotique", "drone", "montage",
    "assemblage", "systeme", "dispositif", "appareil", "boitier electronique", "station",
    "maquette", "projet", "machine", "imprimante", "vehicule", "voiture", "kit",
    "myoelectrique", "emg", "arduino", "raspberry", "esp32", "chargeur",
    "vis", "boulon", "ecrou", "rondelle", "visserie", "tige filetee", "filetage",
    "helicoptere", "avion", "fusee", "satellite", "moteur thermique", "reducteur",
)


_NOMBRE = r"(\d+(?:[.,]\d+)?)"
# Caracteristiques de visserie dictees : (cle, expression). Le petit modele en oublie
# parfois une (le diametre mineur surtout) : Jarvis les impose lui-meme.
_CARACTERISTIQUES = (
    ("diametre_mineur", r"diametre (?:inferieur|mineur|interieur|du noyau|de noyau|a fond de filet)"
                        r"(?: de| a| =| :)?\s*" + _NOMBRE),
    ("diametre", r"diametre (?:nominal|exterieur|majeur)(?: de| a| =| :)?\s*" + _NOMBRE),
    ("diametre", r"\bm\s?" + _NOMBRE + r"\b"),
    ("pas", r"\bpas(?: de| a| =| :)?\s*" + _NOMBRE),
    ("longueur", r"\blongueur(?: de| a| =| :| sous tete(?: de)?)?\s*" + _NOMBRE),
)


def imposer_caracteristiques(nomenclature, description):
    """Applique aux vis et ecrous les valeurs que l'utilisateur a dictees (diametre
    nominal et mineur, pas, longueur), si le modele les a changees ou oubliees.
    Renvoie (nomenclature, [corrections])."""
    from core.util import sans_accents
    texte = sans_accents(str(description or "").lower()).replace("-", " ")
    valeurs = {}
    for cle, motif in _CARACTERISTIQUES:
        trouve = re.search(motif, texte)
        if trouve and cle not in valeurs:
            valeurs[cle] = float(trouve.group(1).replace(",", "."))
    corrections = []
    # Visserie ajoutee d'office dans un systeme (vis M3 au hasard...) : retiree si
    # l'utilisateur n'en parle pas. Une piece de visserie seule reste, evidemment.
    demandee = re.search(r"\b(vis|boulons?|ecrous?|rondelles?|visserie|goujons?|tiges? filetees?|"
                         r"filetages?|fixations?)\b", texte)
    autres = [p for p in nomenclature["pieces"] if p["forme"] not in VISSERIE]
    if not demandee and autres and len(autres) < len(nomenclature["pieces"]):
        portees = {p["nom"] for p in nomenclature["pieces"] if p["forme"] in VISSERIE}
        corrections.append("Visserie non demandee retiree : " + ", ".join(sorted(portees)))
        nomenclature = valider(dict(nomenclature, pieces=[
            p for p in nomenclature["pieces"]
            if p["forme"] not in VISSERIE and (p.get("sur") or {}).get("piece") not in portees]))
    visserie = [p for p in nomenclature["pieces"] if p["forme"] in ("vis", "ecrou")]
    if not valeurs or not visserie or len({p["forme"] for p in visserie} - {"ecrou"}) > 1:
        return nomenclature, corrections
    pieces = []
    for p in nomenclature["pieces"]:
        if p["forme"] in ("vis", "ecrou"):
            dims = dict(p["dimensions"])
            for cle, valeur in valeurs.items():
                if cle == "longueur" and p["forme"] != "vis":
                    continue
                if dims.get(cle) != valeur:
                    corrections.append(f"« {p['nom']} » : {cle} {dims.get(cle, 'absent')} -> {valeur:g} "
                                       "(valeur dictee)")
                    dims[cle] = valeur
            p = dict(p, dimensions=dims)
        pieces.append(p)
    return valider(dict(nomenclature, pieces=pieces)), corrections


_LAMES = re.compile(r"\b(pales?|helices?|ailes?|lames?|ailerons?|empennages?)\b")


def corriger_formes(nomenclature):
    """Corrige les formes que les petits modeles choisissent mal malgre la consigne :
    une pale (helice, aile...) en cylindre devient une lame plate ; un cylindre long
    attache sur un cote (poutre de queue, bras) est couche dans la direction du cote.
    Renvoie (nomenclature, [corrections])."""
    corrections, pieces = [], []
    for p in nomenclature["pieces"]:
        p = dict(p)
        d = p["dimensions"]
        if p["forme"] in ("cylindre", "tube") and _LAMES.search(_cle(p["nom"])):
            longueur = max(d["hauteur"], d["diametre"])
            p["forme"] = "boite"
            p["dimensions"] = {"longueur": longueur, "largeur": round(max(longueur * 0.08, 8), 1),
                               "hauteur": round(max(longueur * 0.01, 2), 1)}
            p["rotation"] = [0, 0, p["rotation"][2]]
            corrections.append(f"« {p['nom']} » : {d} -> lame plate {p['dimensions']}")
        elif (p["forme"] in ("cylindre", "tube", "cone") and not any(p["rotation"])
              and (p.get("sur") or {}).get("cote") in ("avant", "arriere", "gauche", "droite")
              and d["hauteur"] > 2.5 * max(d.get("diametre", 0), d.get("diametre_bas", 0))):
            cote = p["sur"]["cote"]
            p["rotation"] = {"avant": [0, 90, 0], "arriere": [0, -90, 0],
                             "gauche": [-90, 0, 0], "droite": [90, 0, 0]}[cote]
            corrections.append(f"« {p['nom']} » couche vers l'{cote}" if cote[0] in "aeiou"
                               else f"« {p['nom']} » couche vers la {cote}")
        pieces.append(p)
    if not corrections:
        return nomenclature, []
    return valider(dict(nomenclature, pieces=pieces)), corrections


def est_visserie(description):
    """Vrai pour une demande de visserie (vis, boulon, ecrou...) : formes ISO de Jarvis."""
    from core.util import sans_accents
    texte = " " + re.sub(r"[^a-z0-9]+", " ", sans_accents(str(description).lower())) + " "
    return any(f" {mot} " in texte or f" {mot}s " in texte
               for mot in ("vis", "boulon", "ecrou", "rondelle", "visserie", "goujon",
                           "tige filetee", "filetage"))


def est_conceptuelle(nomenclature):
    """Vrai si la maquette contient des formes simplifiees (pas seulement de la visserie)."""
    return any(p["forme"] not in EXACTES for p in (nomenclature or {}).get("pieces", []))


def est_assemblage(description):
    """Vrai si la demande decrit un objet a plusieurs composants plutot qu'une piece."""
    from core.util import sans_accents
    texte = " " + re.sub(r"[^a-z0-9]+", " ", sans_accents(str(description).lower())) + " "
    return any(f" {mot} " in texte or f" {mot}s " in texte for mot in MOTS_ASSEMBLAGE)
