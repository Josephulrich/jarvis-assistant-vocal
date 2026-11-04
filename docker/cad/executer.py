"""Execute un script CadQuery DANS le conteneur isole et exporte la piece ou l'assemblage.

Monte en lecture seule dans le conteneur (/app/executer.py) par tools/cad.py ;
le dossier de travail /work contient piece.py (le script).

    python /app/executer.py apercu            -> /work/apercu.stl (+ apercu_N.stl) + infos.json
    python /app/executer.py export step [stl] -> /work/piece.step (puis piece.stl...)
    python /app/executer.py plan              -> /work/plan.json (vues projetees du plan cote)
    python /app/executer.py importer          -> /work/source.step | .iges | .brep (fichier de
                                                 l'utilisateur) -> apercu par piece + infos.json

Le script definit SOIT `result` (une piece), SOIT `assemblage` : liste de
{"nom", "categorie", "forme"} (maquette a plusieurs composants, voir
core/cad_assemblage.py). Il peut aussi remplir `avertissements` (liste de textes).

Codes de sortie : 0 = ok, 2 = erreur dans le script, 3 = resultat inexploitable.
Les messages d'erreur (stderr) sont renvoyes au modele pour qu'il corrige.
"""
import json
import math
import sys
import traceback
from pathlib import Path

import cadquery as cq

TRAVAIL = Path("/work")

# Exporteurs finaux d'une forme unique : ajouter un format = ajouter une ligne ici
# (et dans tools/cad.py). Un assemblage passe par exporter_assemblage().
EXPORTEURS = {
    "step": lambda forme, chemin: cq.exporters.export(forme, str(chemin), exportType="STEP"),
    "stl": lambda forme, chemin: cq.exporters.export(
        forme, str(chemin), exportType="STL", tolerance=0.01, angularTolerance=0.1),
}

# Couleurs par categorie de composant (STEP final), proches de la page d'apercu.
COULEURS = {
    "structure": (0.55, 0.62, 0.68), "electronique": (0.10, 0.55, 0.30),
    "mecanique": (0.70, 0.70, 0.75), "actionneur": (0.85, 0.45, 0.10),
    "capteur": (0.20, 0.50, 0.90), "alimentation": (0.85, 0.20, 0.20),
    "connectique": (0.85, 0.75, 0.20), "interface": (0.60, 0.30, 0.85),
}


def erreur(code, message):
    print(message, file=sys.stderr)
    sys.exit(code)


def executer_script():
    """Execute piece.py et renvoie son espace de noms."""
    source = (TRAVAIL / "piece.py").read_text(encoding="utf-8")
    espace = {"cq": cq, "cadquery": cq, "math": math, "__name__": "piece"}
    try:
        exec(compile(source, "piece.py", "exec"), espace)
    except Exception:
        # Seulement les lignes utiles (celles de piece.py et l'erreur finale).
        lignes = traceback.format_exc().splitlines()
        utiles = [l for l in lignes if "piece.py" in l or not l.startswith("  ")]
        erreur(2, "\n".join(utiles[-12:]))
    if "result" not in espace and "assemblage" not in espace:
        erreur(3, "Le script ne definit pas de variable `result`.")
    return espace


def en_forme(resultat, quoi="`result`"):
    """Workplane ou Shape -> une seule forme CadQuery (compound si plusieurs solides)."""
    if isinstance(resultat, cq.Workplane):
        formes = [o for o in resultat.vals() if isinstance(o, cq.Shape)]
        if not formes:
            erreur(3, f"{quoi} ne contient aucune forme (pile vide : manque-t-il un "
                      "extrude, un box ou un union ?).")
        resultat = formes[0] if len(formes) == 1 else cq.Compound.makeCompound(formes)
    if not isinstance(resultat, cq.Shape):
        erreur(3, f"{quoi} doit etre un cq.Workplane ou une forme, pas {type(resultat).__name__}.")
    if not resultat.Solids():
        erreur(3, f"{quoi} ne contient aucun solide (seulement des faces ou des esquisses : "
                  "il faut extruder).")
    if not resultat.isValid():
        erreur(3, f"La forme de {quoi} est geometriquement invalide (auto-intersection ?).")
    return resultat


def lire_pieces(espace):
    """[(nom, categorie, forme)] : un element pour `result`, un par composant sinon."""
    if "assemblage" not in espace:
        forme = en_forme(espace["result"])
        solides = forme.Solids()
        if len(solides) > 1:                 # plusieurs corps : chacun eclatable dans l'apercu
            return [(f"Corps {i}", "structure", s) for i, s in enumerate(solides, 1)]
        return [("Piece", "structure", forme)]
    pieces = []
    for i, p in enumerate(espace["assemblage"] or [], 1):
        nom = str(p.get("nom") or f"Piece {i}")
        pieces.append((nom, str(p.get("categorie") or "structure"),
                       en_forme(p.get("forme"), f"la piece « {nom} »")))
    if not pieces:
        erreur(3, "`assemblage` est vide.")
    return pieces


def _boite(forme):
    try:                                    # boite exacte (la rapide gonfle les surfaces courbes)
        from OCP.Bnd import Bnd_Box
        from OCP.BRepBndLib import BRepBndLib
        boite = Bnd_Box()
        boite.SetGap(0.0)                    # et pas le maillage : 10,2 mm mesures pour 10
        BRepBndLib.AddOptimal_s(forme.wrapped, boite, False, False)
        b = cq.BoundBox(boite)
    except Exception:
        b = forme.BoundingBox()
    return b, [round(b.xlen, 2), round(b.ylen, 2), round(b.zlen, 2)]


def percages(forme, limite_faces=1500):
    """Trous cylindriques mesures sur le solide : [{diametre, x, y, z, axe}]. Une surface
    cylindrique dont la matiere est a l'exterieur est un trou ; un conge n'en est pas un."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    if len(forme.Faces()) > limite_faces:           # filetages : mesure hors de portee
        return None
    trouves = {}
    for face in forme.Faces():
        if face.geomType() != "CYLINDER":
            continue
        surface = BRepAdaptor_Surface(face.wrapped)
        cylindre = surface.Cylinder()
        u = (surface.FirstUParameter() + surface.LastUParameter()) / 2
        v = (surface.FirstVParameter() + surface.LastVParameter()) / 2
        point = surface.Value(u, v)
        axe, origine = cylindre.Axis().Direction(), cylindre.Location()
        vers_point = cq.Vector(point.X() - origine.X(), point.Y() - origine.Y(), point.Z() - origine.Z())
        direction = cq.Vector(axe.X(), axe.Y(), axe.Z())
        radial = vers_point - direction * vers_point.dot(direction)
        pied = cq.Vector(point.X(), point.Y(), point.Z()) - radial
        if face.normalAt(cq.Vector(point.X(), point.Y(), point.Z())).dot(radial) >= 0:
            continue                                # surface convexe : exterieur, pas un trou
        nom_axe = max(zip("XYZ", (abs(axe.X()), abs(axe.Y()), abs(axe.Z()))), key=lambda c: c[1])[0]
        bas = pied - direction * pied.dot(direction)  # position sur le plan normal a l'axe
        cle = (nom_axe, round(cylindre.Radius(), 3), round(bas.x, 2), round(bas.y, 2), round(bas.z, 2))
        trouves.setdefault(cle, {"diametre": round(2 * cylindre.Radius(), 3), "axe": nom_axe,
                                 "x": round(bas.x, 2), "y": round(bas.y, 2), "z": round(bas.z, 2)})
    return list(trouves.values())


VUES = {"face": ((0, -1, 0), (1, 0, 0)), "dessus": ((0, 0, 1), (1, 0, 0)),
        "droite": ((1, 0, 0), (0, 1, 0)), "iso": ((1, -1, 1), (1, 1, 0))}


def _polylignes(compose):
    from OCP.BRepLib import BRepLib
    if compose is None or compose.IsNull():
        return []
    BRepLib.BuildCurves3d_s(compose)
    lignes = []
    for arete in cq.Shape.cast(compose).Edges():
        pas = 1 if arete.geomType() == "LINE" else max(16, min(96, int(arete.Length() / 2)))
        points = [arete.positionAt(i / pas) for i in range(pas + 1)]
        lignes.append([[round(p.x, 3), round(p.y, 3)] for p in points])
    return lignes


def projeter(forme, direction, axe_x):
    """Vraie projection du solide, lignes visibles et cachees (algorithme HLR)."""
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    from OCP.HLRAlgo import HLRAlgo_Projector
    from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape
    algo = HLRBRep_Algo()
    algo.Add(forme.wrapped)
    algo.Projector(HLRAlgo_Projector(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(*direction), gp_Dir(*axe_x))))
    algo.Update()
    algo.Hide()
    formes = HLRBRep_HLRToShape(algo)
    return {"visibles": _polylignes(formes.VCompound()) + _polylignes(formes.OutLineVCompound())
            + _polylignes(formes.Rg1LineVCompound()),
            "cachees": _polylignes(formes.HCompound()) + _polylignes(formes.OutLineHCompound())}


def plan(pieces, espace):
    """/work/plan.json : les vues du plan cote. La visserie a filet helicoidal est trop
    lourde a projeter (plus de 3 min) et se lit a la nomenclature : elle est laissee de
    cote et signalee sur le plan."""
    visserie = {p.get("nom") for p in espace.get("assemblage") or [] if p.get("visserie")}
    omises = [n for n, _, f in pieces if n in visserie or len(f.Faces()) > 600]
    gardees = [f for n, _, f in pieces if n not in omises]
    if not gardees:
        erreur(3, "Piece trop detaillee pour un plan (filetage complet).")
    ensemble = cq.Compound.makeCompound(gardees)
    b, dims = _boite(cq.Compound.makeCompound([f for _, _, f in pieces]))
    trous = percages(ensemble)
    for trou in trous or []:                        # origine du plan : le coin bas de la piece
        trou.update(x=round(trou["x"] - b.xmin, 2) if trou["axe"] != "X" else 0.0,
                    y=round(trou["y"] - b.ymin, 2) if trou["axe"] != "Y" else 0.0,
                    z=round(trou["z"] - b.zmin, 2) if trou["axe"] != "Z" else 0.0)
    donnees = {"vues": {nom: projeter(ensemble, *vue) for nom, vue in VUES.items()},
               "dimensions": dims, "percages": trous or [], "omises": omises}
    (TRAVAIL / "plan.json").write_text(json.dumps(donnees), encoding="utf-8")


def apercu(pieces, avertissements, tolerance=0.05):
    """STL d'apercu par piece (apercu_N.stl) + global (apercu.stl) + infos.json."""
    ensemble = cq.Compound.makeCompound([f for _, _, f in pieces])
    cq.exporters.export(ensemble, str(TRAVAIL / "apercu.stl"), exportType="STL",
                        tolerance=tolerance, angularTolerance=0.3)
    details = []
    for i, (nom, categorie, forme) in enumerate(pieces):
        cq.exporters.export(forme, str(TRAVAIL / f"apercu_{i}.stl"), exportType="STL",
                            tolerance=tolerance, angularTolerance=0.3)
        b, dims = _boite(forme)
        details.append({"nom": nom, "categorie": categorie, "fichier": i, "dimensions": dims,
                        "centre": [round(b.center.x, 2), round(b.center.y, 2), round(b.center.z, 2)]})
    _, dims = _boite(ensemble)
    infos = {
        # Au centieme, sans la marge par defaut de la boite englobante d'OpenCascade.
        "dimensions": dims,
        "volume": round(sum(f.Volume() for _, _, f in pieces), 1),
        "solides": sum(len(f.Solids()) for _, _, f in pieces),
        "faces": sum(len(f.Faces()) for _, _, f in pieces),
        "percages": percages(ensemble),
        "pieces": details,
        "avertissements": [str(a)[:160] for a in avertissements][:20],
    }
    (TRAVAIL / "infos.json").write_text(json.dumps(infos, ensure_ascii=False), encoding="utf-8")


def exporter_assemblage(pieces, formats):
    """STEP : assemblage aux composants nommes et colores. STL : maillage unique."""
    for fmt in formats:
        if fmt not in EXPORTEURS:
            erreur(3, f"Format inconnu : {fmt}")
        chemin = TRAVAIL / f"piece.{fmt}"
        if fmt == "step":
            assy = cq.Assembly(name="assemblage")
            for nom, categorie, forme in pieces:
                assy.add(forme, name=nom, color=cq.Color(*COULEURS.get(categorie, COULEURS["structure"])))
            assy.export(str(chemin))
        else:
            EXPORTEURS[fmt](cq.Compound.makeCompound([f for _, _, f in pieces]), chemin)


# ------------------------------------------------------------------ import d'un modele

MAX_PIECES_IMPORT = 80      # au-dela, les plus petites pieces sont regroupees
# Noms d'instance generes par les logiciels (SolidWorks : NAUO12), sans interet a afficher.
import re
_NOM_TECHNIQUE = re.compile(r"(?i)(nauo|solid|body|corps|part|piece|component|instance|shape|"
                            r"open cascade step translator.*)?[\s#._-]*\d*")


def _pieces_step_nommees(chemin):
    """[(nom, forme)] des pieces d'un STEP d'assemblage, avec leurs noms (XCAF).
    Leve une exception si le fichier n'a pas de structure lisible."""
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDF import TDF_Label, TDF_LabelSequence
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopLoc import TopLoc_Location
    from OCP.XCAFDoc import XCAFDoc_DocumentTool

    doc = TDocStd_Document(TCollection_ExtendedString("XmlOcaf"))
    lecteur = STEPCAFControl_Reader()
    lecteur.SetNameMode(True)
    if lecteur.ReadFile(str(chemin)) != IFSelect_RetDone or not lecteur.Transfer(doc):
        raise ValueError("lecture XCAF impossible")
    outil = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())

    def nom_de(label):
        attribut = TDataStd_Name()
        if label.FindAttribute(TDataStd_Name.GetID_s(), attribut):
            return attribut.Get().ToExtString().strip()
        return ""

    pieces = []

    def parcourir(label, position, nom):
        if outil.IsReference_s(label):
            cible = TDF_Label()
            outil.GetReferredShape_s(label, cible)
            parcourir(cible, position.Multiplied(outil.GetLocation_s(label)),
                      nom_de(label) or nom_de(cible) or nom)
        elif outil.IsAssembly_s(label):
            composants = TDF_LabelSequence()
            outil.GetComponents_s(label, composants)
            for i in range(1, composants.Length() + 1):
                parcourir(composants.Value(i), position, nom)
        else:
            forme = cq.Shape.cast(outil.GetShape_s(label).Moved(position))
            solides = forme.Solids() or [forme]
            # Nom d'instance s'il est parlant (pas « 1 », « NAUO3 »...), sinon nom de la piece.
            parlants = [n for n in (nom, nom_de(label)) if n and not _NOM_TECHNIQUE.fullmatch(n)]
            base = (parlants[0] if parlants else "Piece").removesuffix("_part")
            for j, solide in enumerate(solides, 1):
                pieces.append((base if len(solides) == 1 else f"{base} ({j})", solide))

    libres = TDF_LabelSequence()
    outil.GetFreeShapes(libres)
    for i in range(1, libres.Length() + 1):
        parcourir(libres.Value(i), TopLoc_Location(), "")
    if not pieces:
        raise ValueError("aucune piece")
    return pieces


def _lire_iges(chemin):
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.IGESControl import IGESControl_Reader
    lecteur = IGESControl_Reader()
    if lecteur.ReadFile(str(chemin)) != IFSelect_RetDone:
        raise ValueError("lecture IGES impossible")
    lecteur.TransferRoots()
    return cq.Shape.cast(lecteur.OneShape())


def importer():
    """Fichier CAO (/work/source.step, .iges ou .brep) -> apercu par piece, nommees si possible."""
    source = next((TRAVAIL / f"source.{e}" for e in ("step", "iges", "brep")
                   if (TRAVAIL / f"source.{e}").is_file()), None)
    if source is None:
        erreur(3, "Aucun fichier source a importer.")
    avertissements = []
    try:
        if source.suffix != ".step":
            raise ValueError("pas de structure d'assemblage")
        brutes = _pieces_step_nommees(source)
    except Exception as e:                    # sans structure : on decoupe en solides
        if source.suffix == ".step":
            avertissements.append(f"Noms des pieces illisibles ({str(e)[:60]}) : numerotees.")
        try:
            if source.suffix == ".step":
                forme = cq.importers.importStep(str(source)).val()
            elif source.suffix == ".iges":
                forme = _lire_iges(source)
            else:
                forme = cq.importers.importBrep(str(source)).val()
        except Exception as e2:
            erreur(3, f"Fichier {source.suffix[1:].upper()} illisible : {str(e2)[:200]}")
        brutes = [(f"Piece {i}", s) for i, s in enumerate(forme.Solids() or [forme], 1)]
    brutes = _noms_uniques(brutes)
    brutes = [(n, f) for n, f in brutes if f is not None and not f.isNull()]
    if not brutes:
        erreur(3, "Le fichier STEP ne contient aucune forme.")
    if len(brutes) > MAX_PIECES_IMPORT:      # les plus grosses a part, le reste regroupe
        brutes.sort(key=lambda nf: -_volume(nf[1]))
        reste = brutes[MAX_PIECES_IMPORT - 1:]
        brutes = brutes[:MAX_PIECES_IMPORT - 1] + [
            (f"Petites pieces ({len(reste)})", cq.Compound.makeCompound([f for _, f in reste]))]
        avertissements.append(f"{len(reste)} petites pieces regroupees en une seule.")
    ensemble = cq.Compound.makeCompound([f for _, f in brutes])
    _, dims = _boite(ensemble)
    diagonale = max(1.0, sum(d * d for d in dims) ** 0.5)
    apercu([(n, "structure", f) for n, f in brutes], avertissements, tolerance=diagonale / 1500)


def _noms_uniques(brutes):
    """« Piston ring », « Piston ring 2 »... : la legende distingue les instances."""
    vus, sortie = {}, []
    for nom, forme in brutes:
        vus[nom] = vus.get(nom, 0) + 1
        sortie.append((nom if vus[nom] == 1 else f"{nom} {vus[nom]}", forme))
    return sortie


def _volume(forme):
    try:
        return abs(forme.Volume())
    except Exception:
        return 0.0


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "apercu"
    if mode == "importer":
        importer()
        return
    espace = executer_script()
    pieces = lire_pieces(espace)
    if mode == "apercu":
        apercu(pieces, espace.get("avertissements") or [])
    elif mode == "plan":
        plan(pieces, espace)
    elif mode == "export":
        formats = sys.argv[2:] or ["step"]
        if "assemblage" in espace:
            exporter_assemblage(pieces, formats)
        else:
            for fmt in formats:
                if fmt not in EXPORTEURS:
                    erreur(3, f"Format inconnu : {fmt}")
                EXPORTEURS[fmt](en_forme(espace["result"]), TRAVAIL / f"piece.{fmt}")
    else:
        erreur(3, f"Mode inconnu : {mode}")


if __name__ == "__main__":
    main()
