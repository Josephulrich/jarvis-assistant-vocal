"""Execute un script SchemDraw ecrit par le modele de langage et enregistre le schema en SVG.

Lance par tools/schema_electronique.py dans un PROCESSUS A PART (python -I, dossier de
travail jetable, environnement vide, delai limite) :

    python -I core/schema_executer.py <script.py> <sortie.svg> [iec|ieee]

Symboles normalises IEC par defaut (resistance rectangulaire, comme en France) ; « ieee »
donne les symboles americains (resistance en zigzag).

Le code du modele n'est pas digne de confiance. Defense en profondeur, sans Docker :
  1. controle statique (verifier) : aucun import, aucun nom ni attribut commencant par
     « _ », aucun acces aux cadres d'execution (gi_frame, f_globals...), ni open/eval/exec,
     ni d'ecriture de fichier (save, savefig...) ;
  2. le script ne voit QUE : `schemdraw.Drawing`, les classes de composants sous `elm`,
     `math`, et quelques fonctions sures (range, len, min, max...). Pas de module schemdraw
     complet, pas d'os, pas de sys ;
  3. c'est l'executeur, pas le script, qui ecrit le SVG, a l'endroit qu'on lui donne.

Sortie : le SVG, et sur stdout une ligne JSON {"composants": {...}, "total": n}.
Erreur : message lisible sur stderr (renvoye au modele pour qu'il corrige), code 1.
"""
import ast
import json
import math
import re
import sys
from types import SimpleNamespace

# Ce que le modele n'ecrit jamais : on retire ces imports (ils sont fournis), le reste
# des imports est refuse.
_IMPORTS_FOURNIS = re.compile(r"\s*(import schemdraw(\.elements)?( as \w+)?|"
                              r"from schemdraw(\.elements)? import .*|import math)\s*$")
_NOMS_INTERDITS = {"open", "exec", "eval", "compile", "input", "globals", "locals", "vars",
                   "getattr", "setattr", "delattr", "hasattr", "breakpoint", "help", "exit",
                   "quit", "type", "object", "super", "memoryview", "bytearray", "classmethod",
                   "staticmethod", "property", "dir", "id", "print"}
_ATTRIBUTS_INTERDITS = {"save", "savefig", "get_imagedata", "use", "fig", "ax", "show", "draw",
                        "interactive", "canvas", "outfile", "saveopts", "backend", "format",
                        "format_map", "mro", "drawing_stack"}
_ATTRIBUTS_INTERNES = re.compile(r"^(gi|cr|ag|f|tb|co)_")
_MOTS_CLES_INTERDITS = {"file", "canvas", "show"}

# Elements qui ne sont pas des composants : fils, points, textes, cadres.
NON_COMPOSANTS = {"Line", "Wire", "Dot", "DotDotDot", "Label", "Annotate", "Gap", "Arrow",
                  "Arrowhead", "Tag", "Rect", "EncircleBox", "Encircle", "Container",
                  "ElementDrawing", "ElementImage", "CurrentLabel", "CurrentLabelInline",
                  "LoopArrow", "LoopCurrent", "ZLabel", "VoltageLabelArc", "OrthoLines",
                  "RightLines", "BusLine", "DataBusLine", "BusConnect", "Arc2", "Arc3", "ArcN",
                  "ArcZ", "ArcLoop", "NoConnect"}
# Masses, alimentations et bornes : utiles, mais ce ne sont pas des composants du circuit.
REPERES = {"Ground", "GroundChassis", "GroundSignal", "Vdd", "Vss", "Antenna", "Terminal"}

BUILTINS_PERMIS = {nom: __builtins__[nom] if isinstance(__builtins__, dict) else getattr(__builtins__, nom)
                   for nom in ("range", "len", "min", "max", "abs", "round", "enumerate", "zip",
                               "list", "tuple", "dict", "float", "int", "str", "bool", "sum",
                               "sorted", "reversed", "True", "False", "None")}


def nettoyer(code):
    """Retire les imports de schemdraw / math (fournis par l'executeur)."""
    return "\n".join(l for l in str(code).splitlines() if not _IMPORTS_FOURNIS.fullmatch(l)).strip() + "\n"


def verifier(code):
    """Leve ValueError (message pour le modele) si le script sort du cadre permis."""
    try:
        arbre = ast.parse(code, filename="schema.py")
    except SyntaxError as e:
        raise ValueError(f"Erreur de syntaxe ligne {e.lineno} : {e.msg}") from None
    for noeud in ast.walk(arbre):
        if isinstance(noeud, (ast.Import, ast.ImportFrom)):
            raise ValueError("Aucun import : `schemdraw`, `elm` et `math` sont deja fournis.")
        if isinstance(noeud, (ast.Global, ast.Nonlocal, ast.ClassDef, ast.AsyncFunctionDef,
                              ast.Await, ast.Yield, ast.YieldFrom)):
            raise ValueError(f"Construction interdite : {type(noeud).__name__}.")
        if isinstance(noeud, ast.Name):
            if noeud.id.startswith("_"):
                raise ValueError(f"Nom interdit : {noeud.id}.")
            if noeud.id in _NOMS_INTERDITS:
                raise ValueError(f"Appel interdit : {noeud.id}.")
        if isinstance(noeud, ast.Attribute):
            if (noeud.attr.startswith("_") or noeud.attr in _ATTRIBUTS_INTERDITS
                    or _ATTRIBUTS_INTERNES.match(noeud.attr)):
                raise ValueError(f"Attribut interdit : .{noeud.attr} (l'executeur enregistre "
                                 "lui-meme le schema).")
        if isinstance(noeud, ast.keyword) and noeud.arg in _MOTS_CLES_INTERDITS:
            raise ValueError(f"Argument interdit : {noeud.arg}=.")
    if not any(isinstance(n, ast.Attribute) and n.attr == "Drawing" for n in ast.walk(arbre)):
        raise ValueError("Le script doit dessiner dans `with schemdraw.Drawing() as d:`.")


def compter(dessin):
    """{nom de composant: nombre} des vrais composants (sans fils, textes ni masses)."""
    composants = {}
    for element in dessin.elements:
        nom = type(element).__name__
        if nom not in NON_COMPOSANTS and nom not in REPERES:
            composants[nom] = composants.get(nom, 0) + 1
    return composants


def _nom(element):
    """« R1 » (premiere ligne de l'etiquette) ou le type du composant."""
    for etiquette in getattr(element, "_userlabels", []) or []:
        texte = str(getattr(etiquette, "label", "") or "").strip()
        if texte:
            return texte.splitlines()[0]
    return type(element).__name__


def _corps(element, retrait=0.2):
    """Cadre du composant (coordonnees du dessin), reduit de 20 % de chaque cote : on
    ignore les pattes, ou les fils se branchent legitimement."""
    b = element.get_bbox(transform=True, includetext=False)
    dx, dy = (b.xmax - b.xmin) * retrait, (b.ymax - b.ymin) * retrait
    return b.xmin + dx, b.ymin + dy, b.xmax - dx, b.ymax - dy


def _segment_traverse(a, b, cadre):
    """Vrai si le segment horizontal ou vertical [a, b] passe dans le cadre."""
    x0, y0, x1, y1 = cadre
    (ax, ay), (bx, by) = a, b
    if abs(ay - by) < 1e-6:                       # horizontal
        return y0 < ay < y1 and min(ax, bx) < x1 and max(ax, bx) > x0
    if abs(ax - bx) < 1e-6:                       # vertical
        return x0 < ax < x1 and min(ay, by) < y1 and max(ay, by) > y0
    return False


# Bornes a relier, par famille de composants (les deux-bornes : .start et .end). Les circuits
# integres (Ic, Ic555...) et inverseurs a trois positions ne sont pas controles : des broches
# inutilisees y sont normales.
_BORNES = (
    (("NFet", "PFet", "NMos", "PMos", "AnalogNFet", "AnalogPFet", "JFet", "Hemt"),
     ("gate", "drain", "source")),
    (("Bjt", "Igbt", "NpnPhoto", "PnpPhoto", "NpnSchottky", "PnpSchottky"),
     ("base", "collector", "emitter")),
    (("Opamp",), ("in1", "in2", "out")),
    (("Transformer",), ("p1", "p2", "s1", "s2")),
    (("Rectifier",), ("N", "S", "E", "W")),
    (("Relay", "Speaker"), ("in1", "in2")),
    (("Optocoupler",), ("anode", "cathode", "collector", "emitter")),
    (("Potentiometer",), ("start", "end", "tap")),
)
_SANS_CONTROLE = ("Ic", "SwitchSpdt", "SwitchDpdt", "SwitchDpst", "SwitchRotary", "SwitchDIP",
                  "Header", "Jumper", "DB", "DE", "DA", "DC", "DD", "Multiplexer", "Wheatstone",
                  "SevenSegment", "TwoPort", "Nixie")


def bornes(element):
    """{nom: point} des bornes a relier d'un composant, ou {} si non controle."""
    nom = type(element).__name__
    if nom.startswith(_SANS_CONTROLE):
        return {}
    for prefixes, noms in _BORNES:
        if nom.startswith(prefixes):
            return {n: element.absanchors[n] for n in noms if n in element.absanchors}
    if "start" in element.absanchors and "end" in element.absanchors:
        return {"start": element.absanchors["start"], "end": element.absanchors["end"]}
    return {}


def _proche(a, b, tol=0.05):
    return abs(a[0] - b[0]) < tol and abs(a[1] - b[1]) < tol


def _sur_segment(p, a, b, tol=0.05):
    """Vrai si p est sur le fil horizontal ou vertical [a, b] (jonction en T)."""
    if abs(a[1] - b[1]) < tol:
        return abs(p[1] - a[1]) < tol and min(a[0], b[0]) - tol <= p[0] <= max(a[0], b[0]) + tol
    if abs(a[0] - b[0]) < tol:
        return abs(p[0] - a[0]) < tol and min(a[1], b[1]) - tol <= p[1] <= max(a[1], b[1]) + tol
    return False


def _superposes(a, b, c, d, tol=0.05):
    """Vrai si deux fils colineaires (horizontaux ou verticaux) se recouvrent sur une longueur."""
    for axe in (0, 1):
        autre = 1 - axe
        if (abs(a[autre] - b[autre]) < tol and abs(c[autre] - d[autre]) < tol
                and abs(a[autre] - c[autre]) < tol):
            debut = max(min(a[axe], b[axe]), min(c[axe], d[axe]))
            fin = min(max(a[axe], b[axe]), max(c[axe], d[axe]))
            if fin - debut > 0.2:
                return True
    return False


def defauts_de_connexion(dessin):
    """Fils en diagonale, fils qui pendent dans le vide et bornes reliees a rien.
    Renvoie des messages pour le modele (3 au plus)."""
    defauts = []
    fils = []
    for e in dessin.elements:
        if type(e).__name__ in ("Line", "Wire"):
            a, b = e.absanchors["start"], e.absanchors["end"]
            a, b = (float(a[0]), float(a[1])), (float(b[0]), float(b[1]))
            if abs(a[0] - b[0]) > 1e-3 and abs(a[1] - b[1]) > 1e-3:
                defauts.append(f"Fil en diagonale de ({a[0]:.1f}, {a[1]:.1f}) a ({b[0]:.1f}, "
                               f"{b[1]:.1f}) : trace des fils horizontaux puis verticaux (.tox puis .toy).")
            fils.append((e, a, b))
    points = []                                    # (element, point) : toutes les ancres
    for e in dessin.elements:
        for nom, p in e.absanchors.items():
            if nom not in ("xy", "center") or type(e).__name__ in ("Dot", "Ground", "Vdd", "Vss"):
                points.append((e, (float(p[0]), float(p[1]))))
    for i, (_, a, b) in enumerate(fils):
        for _, c, e2 in fils[i + 1:]:
            if _superposes(a, b, c, e2):
                defauts.append(f"Deux fils se superposent vers ({a[0]:.1f}, {a[1]:.1f}) : un seul "
                               "fil suffit, et un fil ne revient jamais sur lui-meme.")
    for fil, a, b in fils:
        for bout in (a, b):
            if not (any(autre is not fil and _proche(bout, q) for autre, q in points)
                    or any(autre is not fil and _sur_segment(bout, x, y) for autre, x, y in fils)):
                defauts.append(f"Un fil s'arrete dans le vide en ({bout[0]:.1f}, {bout[1]:.1f}) : "
                               "relie-le a un composant, ou termine-le par elm.Dot(open=True) "
                               "avec un nom de borne.")
    for e in dessin.elements:
        nom_type = type(e).__name__
        if nom_type in NON_COMPOSANTS or nom_type in REPERES:
            continue
        for borne, p in bornes(e).items():
            p = (float(p[0]), float(p[1]))
            relie = any(autre is not e and _proche(p, q) for autre, q in points) or \
                any(_sur_segment(p, a, b) for _, a, b in fils)
            if not relie:
                defauts.append(f"La borne .{borne} de {_nom(e)} n'est reliee a rien : relie-la "
                               "par un fil (elm.Line().at(...).to(...)).")
    return list(dict.fromkeys(defauts))[:3]


def defauts_de_placement(dessin):
    """Composants qui se chevauchent, fils qui traversent un composant : un schema illisible
    ou faux meme si le script tourne. Renvoie des messages pour le modele (3 au plus)."""
    composants = [e for e in dessin.elements
                  if type(e).__name__ not in NON_COMPOSANTS | REPERES]
    cadres = [(e, _corps(e)) for e in composants]
    defauts = []
    for i, (e1, c1) in enumerate(cadres):
        for e2, c2 in cadres[i + 1:]:
            if c1[0] < c2[2] and c2[0] < c1[2] and c1[1] < c2[3] and c2[1] < c1[3]:
                defauts.append(f"{_nom(e1)} et {_nom(e2)} se chevauchent : ecarte-les.")
    for fil in dessin.elements:
        if type(fil).__name__ not in ("Line", "Wire"):
            continue
        a, b = fil.absanchors["start"], fil.absanchors["end"]
        for e, cadre in cadres:
            # Un fil qui part d'une borne du composant (contacts d'un relais, sortie d'un
            # ampli) le quitte : ce n'est pas une traversee... sauf s'il passe par le centre
            # du composant (il le longe et le court-circuite).
            ancres = [q for n, q in e.absanchors.items() if n not in ("xy", "center")]
            part_du_composant = any(_proche((a[0], a[1]), q) or _proche((b[0], b[1]), q) for q in ancres)
            if part_du_composant:
                x0, y0, x1, y1 = _corps(e, retrait=0.4)
                cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
                cadre = (cx - 0.15, cy - 0.15, cx + 0.15, cy + 0.15)
            if _segment_traverse((a[0], a[1]), (b[0], b[1]), cadre):
                defauts.append(f"Un fil traverse {_nom(e)} : fais-le passer autour du composant.")
    return list(dict.fromkeys(defauts))[:3]


def _toutes_les_classes(classe):
    vues, pile = [], [classe]
    while pile:
        c = pile.pop()
        if c not in vues:
            vues.append(c)
            pile.extend(c.__subclasses__())
    return vues


def _points_tolerants(classe_element):
    """Les petits modeles ecrivent souvent .to(masse) ou .at(r1) avec un COMPOSANT au lieu
    d'un point (KeyError: 0 obscur) : on prend alors sa borne de depart (ou son centre)."""
    def point(valeur):
        if isinstance(valeur, classe_element):
            ancres = valeur.absanchors
            return ancres.get("start", ancres.get("center", ancres.get("xy")))
        return valeur

    for nom in ("at", "to", "tox", "toy", "endpoints"):
        for classe in _toutes_les_classes(classe_element):
            origine = classe.__dict__.get(nom)
            if origine is None or getattr(origine, "_tolerant", False):
                continue

            def enveloppe(self, *args, _origine=origine, **kwargs):
                return _origine(self, *[point(a) for a in args],
                                **{k: point(v) for k, v in kwargs.items()})
            enveloppe._tolerant = True
            setattr(classe, nom, enveloppe)


def executer(code, sortie, norme="iec"):
    """Execute le script et ecrit le SVG. Renvoie les infos. Leve ValueError si le schema
    n'est pas un vrai circuit, ou l'exception du script."""
    import schemdraw
    import schemdraw.elements as elements
    schemdraw.use("svg")
    elements.style(elements.STYLE_IEC if norme != "ieee" else {
        "Resistor": elements.ResistorIEEE, "ResistorVar": elements.ResistorVarIEEE,
        "Potentiometer": elements.PotentiometerIEEE, "Photoresistor": elements.PhotoresistorIEEE,
        "Fuse": elements.FuseUS})
    dessins = []

    class Drawing(schemdraw.Drawing):
        def __init__(self, unit=None, fontsize=None, **_ignores):
            options = {k: v for k, v in (("unit", unit), ("fontsize", fontsize)) if v is not None}
            super().__init__(show=False, **options)
            dessins.append(self)

    _points_tolerants(elements.Element)
    composants = {n: getattr(elements, n) for n in dir(elements)
                  if n[:1].isupper() and isinstance(getattr(elements, n), type)}
    espace = {"__builtins__": dict(BUILTINS_PERMIS), "math": math,
              "schemdraw": SimpleNamespace(Drawing=Drawing), "elm": SimpleNamespace(**composants)}
    exec(compile(code, "schema.py", "exec"), espace)
    dessin = next((d for d in reversed(dessins) if d.elements), None)
    if dessin is None:
        raise ValueError("Aucun element dessine : ajoute les composants dans "
                         "`with schemdraw.Drawing() as d:` (d += elm.Resistor()...).")
    trouves = compter(dessin)
    if sum(trouves.values()) < 2:
        raise ValueError("Ce n'est pas un schema de circuit : dessine les VRAIS composants "
                         "(resistances, transistors, diodes, sources...) relies par des fils, "
                         "pas des blocs ni du texte.")
    # Les defauts de trace (fils superposes, fil qui traverse un composant) ne jettent
    # plus le schema : il est dessine quand meme, et les defauts reviennent comme
    # pistes d'amelioration. La boucle garde la meilleure version (jamais d'impasse).
    defauts = defauts_de_connexion(dessin) + defauts_de_placement(dessin)
    dessin.save(sortie)
    return {"composants": trouves, "total": sum(trouves.values()), "defauts": defauts}


def main(argv):
    if len(argv) not in (3, 4):
        print("usage : schema_executer.py <script.py> <sortie.svg> [iec|ieee]", file=sys.stderr)
        return 2
    code = nettoyer(open(argv[1], encoding="utf-8").read())
    try:
        verifier(code)
        infos = executer(code, argv[2], argv[3] if len(argv) == 4 else "iec")
    except ValueError as e:
        print(f"ValueError: {e}", file=sys.stderr)
        return 1
    except Exception as e:                       # erreur du script : type, message et ligne
        ligne = ""
        tb = e.__traceback__
        while tb is not None:
            if tb.tb_frame.f_code.co_filename == "schema.py":
                ligne = f" (ligne {tb.tb_lineno})"
            tb = tb.tb_next
        print(f"{type(e).__name__}{ligne}: {e}", file=sys.stderr)
        return 1
    print(json.dumps(infos, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
