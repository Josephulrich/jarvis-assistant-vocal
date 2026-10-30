"""Lecture des formats maillés (STL, OBJ, PLY, OFF) pour l'apercu 3D, sans dependance.

Chaque fichier devient une liste de pieces [(nom, triangles)], ou triangles est une
liste plate de flottants (9 par triangle). Un OBJ garde ses objets / groupes (« o », « g »)
comme pieces : la vue eclatee les separe. ecrire_apercu() produit les fichiers que lit la
page web/hud_cad.html (apercu.stl, apercu_N.stl, infos.json).
"""
import json
import re
import struct
from array import array
from pathlib import Path

FORMATS = (".stl", ".obj", ".ply", ".off")
MAX_PIECES = 80


# ------------------------------------------------------------------ lecteurs

def lire_stl(chemin):
    donnees = Path(chemin).read_bytes()
    n = struct.unpack_from("<I", donnees, 80)[0] if len(donnees) >= 84 else 0
    tri = array("f")
    if n and len(donnees) == 84 + 50 * n:                         # binaire
        for i in range(n):
            tri.extend(struct.unpack_from("<9f", donnees, 84 + 50 * i + 12))
    else:                                                         # texte
        for m in re.finditer(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", donnees):
            tri.extend(float(v) for v in m.groups())
    return [(Path(chemin).stem, tri)]


def lire_obj(chemin):
    """Sommets « v », faces « f » (polygones triangules en eventail, indices negatifs
    acceptes) ; chaque « o » / « g » ouvre une nouvelle piece."""
    sommets, pieces = [], []
    nom, tri = Path(chemin).stem, array("f")
    with open(chemin, encoding="utf-8", errors="replace") as f:
        for ligne in f:
            if ligne.startswith("v "):
                x, y, z = ligne.split()[1:4]
                sommets.append((float(x), float(y), float(z)))
            elif ligne.startswith("f "):
                idx = []
                for jeton in ligne.split()[1:]:
                    i = int(jeton.split("/")[0])
                    idx.append(i - 1 if i > 0 else len(sommets) + i)
                for k in range(1, len(idx) - 1):
                    for i in (idx[0], idx[k], idx[k + 1]):
                        tri.extend(sommets[i])
            elif ligne.startswith(("o ", "g ")):
                if len(tri):
                    pieces.append((nom, tri))
                nom, tri = ligne[2:].strip() or f"Partie {len(pieces) + 1}", array("f")
    if len(tri):
        pieces.append((nom, tri))
    return pieces


_PLY_TYPES = {"char": "b", "int8": "b", "uchar": "B", "uint8": "B", "short": "h", "int16": "h",
              "ushort": "H", "uint16": "H", "int": "i", "int32": "i", "uint": "I", "uint32": "I",
              "float": "f", "float32": "f", "double": "d", "float64": "d"}


def lire_ply(chemin):
    donnees = Path(chemin).read_bytes()
    fin = donnees.index(b"end_header") + len(b"end_header")
    fin = donnees.index(b"\n", fin) + 1
    entete = donnees[:fin].decode("ascii", "replace").splitlines()
    fmt = next(l.split()[1] for l in entete if l.startswith("format"))
    elements = []                                   # [(nom, nombre, [proprietes])]
    for l in entete:
        m = l.split()
        if m[:1] == ["element"]:
            elements.append((m[1], int(m[2]), []))
        elif m[:1] == ["property"] and elements:
            elements[-1][2].append(m[1:])
    sommets, tri = [], array("f")
    if fmt == "ascii":
        jetons = iter(donnees[fin:].split())
        lire = lambda t: float(next(jetons)) if t in "fd" else int(next(jetons))   # noqa: E731
    else:
        ordre = "<" if fmt == "binary_little_endian" else ">"
        pos = [fin]

        def lire(t):
            v = struct.unpack_from(ordre + t, donnees, pos[0])[0]
            pos[0] += struct.calcsize(t)
            return v
    for nom, nombre, proprietes in elements:
        for _ in range(nombre):
            valeurs = {}
            for p in proprietes:
                if p[0] == "list":
                    n = lire(_PLY_TYPES[p[1]])
                    valeurs[p[3]] = [lire(_PLY_TYPES[p[2]]) for _ in range(n)]
                else:
                    valeurs[p[1]] = lire(_PLY_TYPES[p[0]])
            if nom == "vertex":
                sommets.append((valeurs["x"], valeurs["y"], valeurs["z"]))
            elif nom == "face":
                idx = valeurs.get("vertex_indices") or valeurs.get("vertex_index") or []
                for k in range(1, len(idx) - 1):
                    for i in (idx[0], idx[k], idx[k + 1]):
                        tri.extend(sommets[i])
    return [(Path(chemin).stem, tri)]


def lire_off(chemin):
    jetons = Path(chemin).read_text(encoding="utf-8", errors="replace")
    jetons = re.sub(r"#.*", "", jetons).split()
    if jetons[0].upper().endswith("OFF"):
        jetons = jetons[1:]
    nv, nf = int(jetons[0]), int(jetons[1])
    pos = 3
    sommets = []
    for _ in range(nv):
        sommets.append(tuple(float(v) for v in jetons[pos:pos + 3]))
        pos += 3
    tri = array("f")
    for _ in range(nf):
        n = int(jetons[pos])
        idx = [int(v) for v in jetons[pos + 1:pos + 1 + n]]
        pos += 1 + n
        for k in range(1, n - 1):
            for i in (idx[0], idx[k], idx[k + 1]):
                tri.extend(sommets[i])
    return [(Path(chemin).stem, tri)]


LECTEURS = {".stl": lire_stl, ".obj": lire_obj, ".ply": lire_ply, ".off": lire_off}


def lire(chemin):
    """[(nom, triangles)] des pieces non vides du fichier. Leve ValueError si illisible."""
    ext = Path(chemin).suffix.lower()
    if ext not in LECTEURS:
        raise ValueError(f"Format {ext} non gere ici.")
    try:
        pieces = [(n, t) for n, t in LECTEURS[ext](chemin) if len(t) >= 9]
    except (ValueError, IndexError, KeyError, struct.error, StopIteration) as e:
        raise ValueError(f"Fichier {ext[1:].upper()} illisible ({e}).") from None
    if not pieces:
        raise ValueError(f"Le fichier {Path(chemin).name} ne contient aucun triangle.")
    return pieces


# ------------------------------------------------------------------ apercu

def _boite(tri):
    xs, ys, zs = tri[0::3], tri[1::3], tri[2::3]
    return (min(xs), max(xs), min(ys), max(ys), min(zs), max(zs))


def _ecrire_stl(chemin, tri):
    n = len(tri) // 9
    with open(chemin, "wb") as f:
        f.write(b"Jarvis".ljust(80, b"\0") + struct.pack("<I", n))
        zero = struct.pack("<3f", 0, 0, 0)
        for i in range(n):
            f.write(zero + struct.pack("<9f", *tri[9 * i:9 * i + 9]) + b"\0\0")


def ecrire_apercu(pieces, travail):
    """Ecrit l'apercu (format de la page) et renvoie infos. Une seule piece : la page la
    decoupe elle-meme en parties connexes (« separer ») ; plusieurs : une par fichier."""
    travail = Path(travail)
    travail.mkdir(parents=True, exist_ok=True)
    avertissements = []
    pieces = [(re.sub(r"\s+", " ", str(n)).strip()[:80] or "Partie", t) for n, t in pieces]
    if len(pieces) > MAX_PIECES:
        pieces.sort(key=lambda nt: -len(nt[1]))
        reste = pieces[MAX_PIECES - 1:]
        fusion = array("f")
        for _, t in reste:
            fusion.extend(t)
        pieces = pieces[:MAX_PIECES - 1] + [(f"Petites pieces ({len(reste)})", fusion)]
        avertissements.append(f"{len(reste)} petites pieces regroupees en une seule.")
    tout = array("f")
    for _, t in pieces:
        tout.extend(t)
    _ecrire_stl(travail / "apercu.stl", tout)
    b = _boite(tout)
    infos = {"dimensions": [round(b[1] - b[0], 1), round(b[3] - b[2], 1), round(b[5] - b[4], 1)],
             "pieces": [], "avertissements": avertissements, "conceptuelle": False}
    if len(pieces) == 1:
        infos["separer"] = True
        return infos
    for i, (nom, t) in enumerate(pieces):
        _ecrire_stl(travail / f"apercu_{i}.stl", t)
        bp = _boite(t)
        infos["pieces"].append({
            "nom": nom, "categorie": "structure", "fichier": i,
            "dimensions": [round(bp[1] - bp[0], 1), round(bp[3] - bp[2], 1), round(bp[5] - bp[4], 1)],
            "centre": [round((bp[0] + bp[1]) / 2, 2), round((bp[2] + bp[3]) / 2, 2),
                       round((bp[4] + bp[5]) / 2, 2)]})
    (travail / "infos.json").write_text(json.dumps(infos, ensure_ascii=False), encoding="utf-8")
    return infos
