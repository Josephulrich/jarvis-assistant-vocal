# --- Visserie ISO (genere par Jarvis) : vis, ecrou, rondelle a filetage helicoidal reel ---
# Ce bloc est recopie tel quel dans les scripts de maquette qui en ont besoin : le script
# exporte reste autonome (CadQuery seul). `cq` et `math` sont fournis par l'executeur.

def _profil_filet(rayon_mineur, rayon_majeur, pas, interieur=False):
    """Profil trapezoidal ISO (60 degres) dans le plan XZ, a la position x = rayon."""
    bas, haut = pas * 0.36, pas * 0.0625            # demi-largeurs a la racine et a la crete
    if interieur:                                   # taraudage : crete vers l'axe
        r0, r1 = rayon_majeur + 0.02, rayon_mineur
    else:                                           # filetage : crete vers l'exterieur
        r0, r1 = rayon_mineur - 0.02, rayon_majeur
    return [(r0, -bas), (r1, -haut), (r1, haut), (r0, bas)]


def filet(diametre, pas, longueur, diametre_mineur=None, interieur=False):
    """Solide helicoidal du filet seul, de z = 0 a z = longueur."""
    rayon_majeur = diametre / 2
    rayon_mineur = (diametre_mineur or diametre - 1.0825 * pas) / 2
    tours = longueur + 2 * pas                      # deborde, puis rogne aux extremites
    helice = cq.Wire.makeHelix(pas, tours, rayon_mineur if not interieur else rayon_majeur)
    profil = cq.Workplane("XZ").polyline(_profil_filet(rayon_mineur, rayon_majeur, pas, interieur)).close()
    brut = profil.sweep(cq.Workplane("XY").add(helice), isFrenet=True).translate((0, 0, -pas))
    gabarit = cq.Workplane("XY").circle(rayon_majeur + pas).extrude(longueur)
    return brut.intersect(gabarit)


def vis(diametre, longueur, pas, diametre_mineur=None, tete="hexagonale", longueur_filetee=None):
    """Vis ISO : tete sous z = 0, tige de z = 0 a z = -longueur... retournee pour que la
    tete soit en haut et la pointe en z = 0 (pose sur la face du dessous)."""
    rayon_mineur = (diametre_mineur or diametre - 1.0825 * pas) / 2
    filetee = min(longueur, longueur_filetee or longueur)
    lisse = longueur - filetee
    # Tige : noyau au diametre mineur sur la partie filetee, plein diametre au-dessus.
    tige = cq.Workplane("XY").circle(rayon_mineur).extrude(filetee)
    if lisse > 0:
        tige = tige.union(cq.Workplane("XY").workplane(offset=filetee).circle(diametre / 2).extrude(lisse))
    tige = tige.union(filet(diametre, pas, filetee, diametre_mineur))
    # Chanfrein d'entree a 45 degres sur la pointe : on rogne par un cone + un cylindre.
    r_bas, r_haut = rayon_mineur - 0.1 * pas, diametre / 2 + 0.1 * pas
    hc = r_haut - r_bas
    enveloppe = cq.Workplane("XY").add(cq.Solid.makeCone(r_bas, r_haut, hc)).union(
        cq.Workplane("XY").workplane(offset=hc).circle(r_haut).extrude(longueur - hc))
    tige = tige.intersect(enveloppe)
    if tete == "aucune":
        return tige
    if tete == "cylindrique":                       # CHC ISO 4762 : D = 1.5 d, H = d, six pans creux
        h = diametre
        corps = cq.Workplane("XY").workplane(offset=longueur).circle(0.75 * diametre).extrude(h)
        corps = corps.cut(cq.Workplane("XY").workplane(offset=longueur + h * 0.45)
                          .polygon(6, 0.5 * diametre / math.cos(math.pi / 6)).extrude(h))
    elif tete == "fraisee":                         # ISO 10642 : cone a 90 degres
        h = diametre * 0.6
        corps = cq.Workplane("XY").add(cq.Solid.makeCone(diametre / 2, diametre, h)
                                       .translate(cq.Vector(0, 0, longueur - h)))
        return tige.union(corps)
    else:                                           # hexagonale ISO 4017 : s ~ 1.6 d, k ~ 0.65 d
        s, h = 1.6 * diametre, 0.65 * diametre
        corps = (cq.Workplane("XY").workplane(offset=longueur)
                 .polygon(6, s / math.cos(math.pi / 6)).extrude(h).edges(">Z or <Z").chamfer(h * 0.08))
    return tige.union(corps)


def ecrou(diametre, pas, epaisseur=None, diametre_mineur=None):
    """Ecrou hexagonal ISO 4032 taraude, pose sur z = 0."""
    s = 1.6 * diametre
    h = epaisseur or 0.8 * diametre
    corps = cq.Workplane("XY").polygon(6, s / math.cos(math.pi / 6)).extrude(h)
    corps = corps.edges(">Z or <Z").chamfer(h * 0.08)
    corps = corps.cut(cq.Workplane("XY").circle(diametre / 2).extrude(h))
    return corps.union(filet(diametre, pas, h, diametre_mineur, interieur=True))


def rondelle(diametre_interieur, diametre_exterieur, epaisseur):
    """Rondelle plate, posee sur z = 0."""
    return (cq.Workplane("XY").circle(diametre_exterieur / 2)
            .circle(diametre_interieur / 2).extrude(epaisseur))
# --- fin visserie ---
