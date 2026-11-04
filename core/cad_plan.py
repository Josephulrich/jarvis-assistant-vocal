"""Plan cote PDF d'une piece : trois vues projetees, une vue isometrique, cotes hors tout,
tableau des percages, nomenclature et cartouche.

Les vues viennent du moteur CAO (docker/cad/executer.py, mode « plan ») : ce sont de vraies
projections du solide, lignes cachees comprises. Le PDF est ecrit directement : aucun
dependance, et il s'ouvre dans n'importe quel lecteur.
"""
from collections import Counter
from datetime import date

LARGEUR, HAUTEUR = 1191.0, 842.0            # A3 paysage, en points
MM = 72 / 25.4
ECHELLES = (10, 5, 2, 1, 0.5, 0.2, 0.1, 0.05, 0.02, 0.01)
ZONES = {"face": (40, 460, 730, 355), "dessus": (40, 40, 730, 410),
         "droite": (790, 540, 370, 275)}
ISO = (790, 300, 370, 230)
_TEXTE, _CARTOUCHE = (790, 40, 370, 250), (790, 40, 370, 62)


def _limites(polylignes):
    xs = [p[0] for ligne in polylignes for p in ligne]
    ys = [p[1] for ligne in polylignes for p in ligne]
    return (min(xs), max(xs), min(ys), max(ys)) if xs else (0.0, 1.0, 0.0, 1.0)


def echelle_commune(vues):
    """Plus grande echelle normalisee ou les trois vues tiennent, cotes comprises."""
    maxi = 100.0
    for nom, (_, _, largeur, hauteur) in ZONES.items():
        x0, x1, y0, y1 = _limites(vues.get(nom, {}).get("visibles") or [])
        maxi = min(maxi, (largeur - 90) / max(x1 - x0, 1e-6), (hauteur - 80) / max(y1 - y0, 1e-6))
    return next((e for e in ECHELLES if e * MM <= maxi), ECHELLES[-1])


def _nom_echelle(e):
    return f"{e:g}:1" if e >= 1 else f"1:{1 / e:g}"


def _encoder(texte):
    brut = str(texte).encode("cp1252", "replace")
    return "".join(f"\\{c:03o}" if c > 126 or c < 32 or c in (40, 41, 92) else chr(c) for c in brut)


class Page:
    def __init__(self):
        self.ops = ["0 0 0 RG 0 0 0 rg 1 J 1 j"]

    def trait(self, epaisseur=0.8, gris=0.0, tirets=False):
        self.ops.append(f"{epaisseur} w {gris} G {'[6 3] 0 d' if tirets else '[] 0 d'}")

    def polyligne(self, points):
        debut, *reste = points
        self.ops.append(f"{debut[0]:.2f} {debut[1]:.2f} m "
                        + " ".join(f"{x:.2f} {y:.2f} l" for x, y in reste) + " S")

    def rectangle(self, x, y, largeur, hauteur):
        self.ops.append(f"{x:.2f} {y:.2f} {largeur:.2f} {hauteur:.2f} re S")

    def texte(self, x, y, contenu, taille=9, gras=False, centre=False, vertical=False):
        decalage = len(str(contenu)) * taille * 0.25 if centre else 0
        matrice = (f"0 1 -1 0 {x:.2f} {y - decalage:.2f}" if vertical
                   else f"1 0 0 1 {x - decalage:.2f} {y:.2f}")
        self.ops.append(f"BT /{'F2' if gras else 'F1'} {taille} Tf {matrice} Tm "
                        f"({_encoder(contenu)}) Tj ET")

    def cote(self, a, b, decalage, valeur, vertical=False):
        """Cote entre deux points d'un meme axe, decalee de la piece, fleches et valeur."""
        self.trait(0.35)
        if vertical:
            (x, y0), y1 = a, b[1]
            xc = x + decalage
            self.polyligne([(x, y0), (xc, y0)])
            self.polyligne([(x, y1), (xc, y1)])
            self.polyligne([(xc, y0), (xc, y1)])
            for y, s in ((y0, 1), (y1, -1)):
                self.polyligne([(xc - 2, y + 7 * s), (xc, y), (xc + 2, y + 7 * s)])
            self.texte(xc - 4, (y0 + y1) / 2, valeur, 10, centre=True, vertical=True)
        else:
            (x0, y), x1 = a, b[0]
            yc = y + decalage
            self.polyligne([(x0, y), (x0, yc)])
            self.polyligne([(x1, y), (x1, yc)])
            self.polyligne([(x0, yc), (x1, yc)])
            for x, s in ((x0, 1), (x1, -1)):
                self.polyligne([(x + 7 * s, yc - 2), (x, yc), (x + 7 * s, yc + 2)])
            self.texte((x0 + x1) / 2, yc + 4, valeur, 10, centre=True)


def _dessiner_vue(page, vue, zone, facteur, titre):
    """Trace une vue centree dans sa zone. Renvoie la boite (x0, x1, y0, y1) tracee."""
    x, y, largeur, hauteur = zone
    x0, x1, y0, y1 = _limites(vue.get("visibles") or [])
    dx = x + largeur / 2 - (x0 + x1) / 2 * facteur
    dy = y + hauteur / 2 - (y0 + y1) / 2 * facteur

    def placer(ligne):
        return [(px * facteur + dx, py * facteur + dy) for px, py in ligne]

    page.trait(0.35, 0.45, tirets=True)
    for ligne in vue.get("cachees") or []:
        if len(ligne) > 1:
            page.polyligne(placer(ligne))
    page.trait(0.9)
    for ligne in vue.get("visibles") or []:
        if len(ligne) > 1:
            page.polyligne(placer(ligne))
    page.texte(x + 4, y + hauteur - 12, titre, 9, gras=True)
    return (x0 * facteur + dx, x1 * facteur + dx, y0 * facteur + dy, y1 * facteur + dy)


def _lignes_percages(percages):
    """« 4 x O6 » puis les positions depuis le coin de reference de la piece."""
    groupes = {}
    for p in percages:
        groupes.setdefault((round(p["diametre"], 2), p.get("axe", "Z")), []).append(p)
    lignes = []
    for (diametre, axe), trous in sorted(groupes.items(), reverse=True):
        lignes.append((f"{len(trous)} x Ø{diametre:g}  axe {axe}", True))
        for trou in trous[:6]:
            lignes.append(("   " + "   ".join(f"{a} {trou[a.lower()]:.2f}" for a in "XYZ"
                                              if a != axe), False))
        if len(trous) > 6:
            lignes.append((f"   ... et {len(trous) - 6} autres", False))
    return lignes


def _bloc_texte(page, donnees, pieces):
    x, y, largeur, hauteur = _TEXTE
    haut = y + hauteur - 12
    lignes = []
    if pieces:
        quantites = Counter(p["nom"].split(" (")[0] for p in pieces)
        lignes.append(("NOMENCLATURE", True))
        lignes += [(f"{i:>2}  {qte} x {nom[:52]}", False)
                   for i, (nom, qte) in enumerate(quantites.items(), 1)][:12]
    else:
        lignes.append(("PERCAGES (origine : coin bas de la piece)", True))
        lignes += _lignes_percages(donnees.get("percages") or []) or [("aucun", False)]
    for texte, gras in lignes[:15]:
        page.texte(x + 4, haut, texte, 8.5, gras=gras)
        haut -= 11.5


def _cartouche(page, titre, facteur, dimensions):
    x, y, largeur, hauteur = _CARTOUCHE
    page.trait(0.9)
    page.rectangle(x, y, largeur, hauteur)
    page.polyligne([(x, y + 38), (x + largeur, y + 38)])
    page.texte(x + 6, y + 45, str(titre)[:62], 11, gras=True)
    page.texte(x + 6, y + 24, f"Echelle {_nom_echelle(facteur / MM)}   Cotes en mm   "
                              f"Hors tout {' x '.join(f'{v:g}' for v in dimensions)}", 8.5)
    page.texte(x + 6, y + 12, "Tolerances generales ISO 2768-m   Matiere : a definir", 8.5)
    page.texte(x + 6, y + 3, f"Genere par Jarvis le {date.today().isoformat()}   A3   "
                             "Projection europeenne", 7)


def contenu(donnees, titre, pieces=None):
    """Instructions PDF de la page."""
    page = Page()
    page.trait(1.2)
    page.rectangle(20, 20, LARGEUR - 40, HAUTEUR - 40)
    vues = donnees["vues"]
    dimensions = donnees.get("dimensions") or []
    facteur = echelle_commune(vues) * MM
    face = _dessiner_vue(page, vues["face"], ZONES["face"], facteur, "VUE DE FACE")
    dessus = _dessiner_vue(page, vues["dessus"], ZONES["dessus"], facteur, "VUE DE DESSUS")
    droite = _dessiner_vue(page, vues["droite"], ZONES["droite"], facteur, "VUE DE DROITE")
    if len(dimensions) == 3:
        dx, dy, dz = dimensions
        page.cote((face[0], face[2]), (face[1], face[2]), -26, f"{dx:g}")
        page.cote((face[0], face[2]), (face[0], face[3]), -26, f"{dz:g}", vertical=True)
        page.cote((dessus[0], dessus[2]), (dessus[0], dessus[3]), -26, f"{dy:g}", vertical=True)
        page.cote((droite[0], droite[2]), (droite[1], droite[2]), -26, f"{dy:g}")
    x0, x1, y0, y1 = _limites(vues["iso"].get("visibles") or [])
    iso = min((ISO[2] - 40) / max(x1 - x0, 1e-6), (ISO[3] - 40) / max(y1 - y0, 1e-6))
    _dessiner_vue(page, {"visibles": vues["iso"].get("visibles")}, ISO, iso, "VUE ISOMETRIQUE")
    _bloc_texte(page, donnees, pieces)
    _cartouche(page, titre, facteur, dimensions)
    if donnees.get("omises"):
        page.texte(ZONES["dessus"][0] + 4, 28, "Visserie filetee non representee sur les vues : "
                   + ", ".join(sorted(set(donnees["omises"])))[:110], 7)
    return "\n".join(page.ops)


def ecrire_pdf(donnees, chemin, titre, pieces=None):
    """Ecrit le plan. `donnees` : plan.json du conteneur ; `pieces` : nomenclature d'un assemblage."""
    flux = contenu(donnees, titre, pieces).encode("latin-1")
    objets = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {LARGEUR:g} {HAUTEUR:g}] /Contents 4 0 R "
         "/Resources << /Font << /F1 5 0 R /F2 6 0 R >> >> >>").encode(),
        b"<< /Length " + str(len(flux)).encode() + b" >>\nstream\n" + flux + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
    ]
    sortie, positions = bytearray(b"%PDF-1.4\n"), []
    for i, objet in enumerate(objets, 1):
        positions.append(len(sortie))
        sortie += f"{i} 0 obj\n".encode() + objet + b"\nendobj\n"
    xref = len(sortie)
    sortie += f"xref\n0 {len(objets) + 1}\n0000000000 65535 f \n".encode()
    sortie += b"".join(f"{p:010d} 00000 n \n".encode() for p in positions)
    sortie += (f"trailer\n<< /Size {len(objets) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n").encode()
    with open(chemin, "wb") as fichier:
        fichier.write(sortie)
    return chemin
