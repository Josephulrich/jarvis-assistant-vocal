"""Recherche de fichiers sur le PC, par nom et mots-cles, sans chemin donne.

  chercher("ma datasheet STM32")  -> Resultat(fichiers=[Trouve...], dossiers=[...], ...)

Seuls les dossiers prioritaires sont fouilles (jamais tout le disque) : Documents,
Telechargements, Bureau, Images, Videos, Musique, les dossiers de projets detectes dans
le profil (source, Projects, STM32CubeIDE...) et ceux de recherche.dossiers_projets.

Rapide : parcours direct (os.scandir) avec un budget de temps (recherche.budget, 4 s).
Si le budget est depasse, le resultat le signale (incomplet) et on propose un INDEX :
une base SQLite locale (donnees/index_fichiers.sqlite, jamais versionnee) des noms de
fichiers, construite en tache de fond, utilisee tant qu'elle a moins de
recherche.index_age_max heures.

Mots-cles : sans accents, articles et verbes retires ; synonymes et traduction
(« fiche technique » -> datasheet, « moteur » -> engine / motor, « cv » -> resume).
Un fichier dont le nom contient tous les mots passe devant ; le dossier parent compte
un peu ; a egalite, le plus recent.
"""
import logging
import math
import os
import re
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from core.config import reglage
from core.util import sans_accents

LOG = logging.getLogger("jarvis.recherche")

RACINE_PROJET = Path(__file__).resolve().parent.parent
INDEX = RACINE_PROJET / "donnees" / "index_fichiers.sqlite"
IGNORES = {"node_modules", ".git", ".svn", ".hg", ".venv", "venv", "env", "__pycache__",
           "site-packages", "appdata", "$recycle.bin", ".cache", "anaconda3", "miniconda3",
           ".gradle", ".m2", ".idea", ".vs", "build", "dist", "debug", "release", "obj",
           ".metadata", ".settings", "temp", "tmp", "cache"}
# Dossiers de projets courants dans le profil (s'ils existent).
PROJETS_AUTO = ("source", "repos", "Projects", "Projets", "projets", "dev", "code", "Code",
                "workspace", "Workspace", "STM32CubeIDE", "OneDrive", "Arduino",
                "PlatformIO", "KiCad", "Fusion 360", "SOLIDWORKS", "project_test")

_VIDES = {
    "le", "la", "les", "l", "un", "une", "des", "du", "de", "d", "mon", "ma", "mes", "ton", "ta",
    "tes", "son", "sa", "ses", "notre", "nos", "ce", "cet", "cette", "dans", "sur", "en", "a",
    "au", "aux", "et", "pour", "avec", "moi", "me", "m", "j", "je", "ai", "que", "qui", "il",
    "est", "ou", "se", "trouve", "trouver", "retrouve", "retrouver", "cherche", "chercher",
    "recherche", "localise", "ouvre", "ouvrir", "affiche", "montre", "lis", "lire", "joue",
    "lance", "fichier", "fichiers", "document", "documents", "dossier", "pc", "ordinateur",
    "disque", "jarvis", "hey", "tu", "peux", "stp", "plait", "s", "te", "veux", "voudrais",
    "aimerais", "besoin", "j", "ai", "avais", "enregistre", "sauvegarde", "telecharge",
    "quelque", "part", "part", "y", "avait", "copie", "version", "nouveau", "nouvelle",
    "qu", "quoi", "contient", "contenu", "dedans", "liste", "fouille", "explore", "parcours",
    "il", "t", "sous", "repertoire",
}
# Synonymes et traductions courantes : chaque mot dit cherche aussi ses equivalents.
SYNONYMES = {
    "cv": ["cv", "resume", "curriculum"], "curriculum": ["cv", "curriculum"],
    "datasheet": ["datasheet", "ds", "fiche"], "fiche": ["fiche", "datasheet"],
    "moteur": ["moteur", "engine", "motor"], "facture": ["facture", "invoice"],
    "photo": ["photo", "img", "image", "dsc", "pxl"], "rapport": ["rapport", "report"],
    "schema": ["schema", "schematic", "sch"], "carte": ["carte", "board", "pcb"],
    "memoire": ["memoire", "thesis"], "these": ["these", "thesis"],
    "cours": ["cours", "course", "lecture"], "lettre": ["lettre", "letter"],
    "contrat": ["contrat", "contract"], "notice": ["notice", "manual", "manuel", "guide"],
    "manuel": ["manuel", "manual", "notice"], "plan": ["plan", "drawing"],
    "bras": ["bras", "arm"], "robot": ["robot", "robotic"], "capteur": ["capteur", "sensor"],
    "alimentation": ["alimentation", "power", "supply"], "piece": ["piece", "part"],
    "assemblage": ["assemblage", "assembly", "asm"], "prothese": ["prothese", "prosthesis", "prosthetic"],
    "vis": ["vis", "screw"], "engrenage": ["engrenage", "gear"], "releve": ["releve", "statement"],
    # Papiers administratifs : les noms de fichiers abregent ou changent de mot.
    "imposition": ["imposition", "impot", "impots", "fiscal"], "impot": ["impot", "imposition", "impots", "fiscal"],
    "impots": ["impots", "impot", "imposition"], "declaration": ["declaration", "decl"],
    "attestation": ["attestation", "attest"], "certificat": ["certificat", "certif", "cert"],
    "identite": ["identite", "cni", "id"], "cni": ["cni", "identite"], "passeport": ["passeport", "passport"],
    "bancaire": ["bancaire", "banque", "bank", "rib"], "rib": ["rib", "iban", "bancaire"],
    "salaire": ["salaire", "paie", "payslip", "bulletin"], "paie": ["paie", "salaire", "payslip", "bulletin"],
    "loyer": ["loyer", "quittance", "rent"], "quittance": ["quittance", "loyer"],
    "assurance": ["assurance", "assu", "insurance"], "sejour": ["sejour", "tds"],
    "scolarite": ["scolarite", "scol"], "diplome": ["diplome", "diploma"],
    "naissance": ["naissance", "birth"], "revenus": ["revenus", "revenu"],
    "temps": ["temps", "stroke"], "facture": ["facture", "fact", "invoice"], "factures": ["factures", "facture", "fact", "invoice"],
}
EXPRESSIONS = {"fiche technique": "datasheet", "data sheet": "datasheet",
               "lettre de motivation": "lettre motivation", "curriculum vitae": "cv",
               "fiche de paie": "paie", "bulletin de salaire": "paie", "titre de sejour": "sejour",
               "carte d identite": "identite", "carte identite": "identite"}


@dataclass
class Trouve:
    chemin: Path
    score: float
    dossier: bool = False

    @property
    def emplacement(self):
        return lisible(self.chemin.parent)


@dataclass
class Resultat:
    mots: list
    fichiers: list = field(default_factory=list)
    lieux: list = field(default_factory=list)
    duree: float = 0.0
    incomplet: bool = False
    source: str = "parcours"          # parcours | index
    total: int = 0                    # nombre de correspondances (avant la limite affichee)
    dossier_cible: Path = None        # « cherche dans le dossier X » : le dossier fouille
    seulement_dossiers: bool = False  # aucun fichier, seulement des dossiers correspondants


# ------------------------------------------------------------------ dossiers

def _norm(texte):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", sans_accents(str(texte).lower())).split())


def lisible(chemin):
    """« Documents\\Cours » plutot que C:\\Users\\...\\Documents\\Cours."""
    chemin = Path(chemin)
    try:
        return "~\\" + str(chemin.relative_to(Path.home()))
    except ValueError:
        return str(chemin)


def dossiers_prioritaires():
    """Dossiers fouilles, dans l'ordre : dossiers connus, projets, puis reglages."""
    from core.fichiers_locaux import DOSSIERS_CONNUS, dossier_connu
    dossiers = [dossier_connu(c) for c in ("documents", "telechargements", "bureau", "images",
                                           "videos", "musique") if c in DOSSIERS_CONNUS]
    maison = Path.home()
    dossiers += [maison / nom for nom in PROJETS_AUTO]
    dossiers += [Path(os.path.expandvars(str(d))).expanduser()
                 for d in (reglage("recherche.dossiers_projets", []) or [])]
    vus, sortie = set(), []
    for d in dossiers:
        try:
            cle = str(d.resolve()).lower()
        except OSError:
            continue
        if d.is_dir() and cle not in vus and not any(cle.startswith(v + os.sep) for v in vus):
            vus.add(cle)
            sortie.append(d)
    return sortie


# ------------------------------------------------------------------ mots-cles

def mots_cles(demande):
    """[[equivalents du mot 1], [equivalents du mot 2]...] a partir de la demande."""
    texte = f" {_norm(demande)} "
    for expression, remplacement in EXPRESSIONS.items():
        texte = texte.replace(f" {expression} ", f" {remplacement} ")
    groupes = []
    for mot in texte.split():
        if mot in _VIDES or (len(mot) < 2 and not mot.isdigit()):
            continue
        equivalents = SYNONYMES.get(mot) or SYNONYMES.get(mot.rstrip("s")) or [mot]
        if mot not in equivalents:
            equivalents = [mot] + equivalents
        if equivalents not in groupes:
            groupes.append(equivalents)
    return groupes


def _prefixe_commun(a, b):
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def _correspond(mot, jetons, colle):
    """Qualite (0 a 1) de la presence d'un mot dans un nom deja normalise (sans accents,
    casse, _ ni -) : 1 jeton identique ; 0.85 debut d'un jeton (« declar » -> declaration) ;
    0.8 colle dans le nom (stm32 dans stm32f407vg) ; 0.75 abreviation dans le nom (« decl »
    pour declaration) ; 0.7 meme racine (impot / imposition) ; sinon 0."""
    if mot in jetons:
        return 1.0
    if mot.isdigit():                       # un nombre : exact, ou colle s'il est assez long
        return 0.9 if len(mot) >= 4 and mot in colle else 0.0
    if len(mot) < 3:
        return 0.0
    meilleur = 0.0
    for j in jetons:
        if j.startswith(mot):
            meilleur = max(meilleur, 0.85)
        elif len(j) >= 3 and not j.isdigit() and mot.startswith(j) and len(j) * 2 >= len(mot):
            meilleur = max(meilleur, 0.75)
        else:
            commun = _prefixe_commun(mot, j)
            if 4 <= commun < min(len(mot), len(j)) and commun >= 0.6 * min(len(mot), len(j)):
                meilleur = max(meilleur, 0.7)
    if not meilleur and len(mot) >= 4 and mot in colle:
        meilleur = 0.8
    return meilleur


def mots_requis(nombre):
    """Combien de mots doivent etre trouves : tous jusqu'a 2, sinon la plupart (60 %)."""
    return nombre if nombre <= 2 else math.ceil(nombre * 0.6)


def noter(chemin, groupes, mtime=0.0):
    """Pertinence d'un chemin : nombre de mots trouves (dans le nom, ou a defaut dans les
    dossiers du chemin, a moitie), puis leur qualite. 0 si trop peu de mots sont trouves.
    Les mots sont cherches separement, dans n'importe quel ordre."""
    brut = str(chemin)
    est_dossier = brut.endswith(("\\", "/"))
    p = Path(brut.rstrip("\\/"))
    nom = _norm(p.name if est_dossier else p.stem)
    jetons, colle = nom.split(), nom.replace(" ", "")
    chemin_dossiers = _norm(" ".join(p.parent.parts[-6:]))
    jetons_chemin, colle_chemin = chemin_dossiers.split(), chemin_dossiers.replace(" ", "")
    trouves, qualite = 0, 0.0
    for groupe in groupes:
        q = max(_correspond(m, jetons, colle) for m in groupe)
        if not q:
            q = 0.5 * max(_correspond(m, jetons_chemin, colle_chemin) for m in groupe)
        if q:
            trouves += 1
            qualite += q
    if not trouves or trouves < mots_requis(len(groupes)):
        return 0.0
    # Nom exact (« CV.pdf ») en tete ; a pertinence egale, le nom le plus court
    # (« 4 Stroke Engine.STEP » avant « 4 Stroke Engine - Piston ring-7.STL »).
    exact = 0.3 if colle == "".join(g[0] for g in groupes) else 0.0
    # Partie entiere // 2 = nombre de mots trouves (mots_trouves) ; le reste departage.
    return trouves * 2 + 0.9 * qualite / len(groupes) + exact - min(len(jetons), 12) * 0.003


def mots_trouves(score):
    return int(score // 2)


# ------------------------------------------------------------------ parcours

def _parcourir(dossiers, groupes, limite_temps, extensions=None):
    debut = time.monotonic()
    trouves, incomplet = [], False
    for racine in dossiers:
        pile = [racine]
        while pile:
            if time.monotonic() - debut > limite_temps:
                incomplet = True
                return trouves, incomplet
            dossier = pile.pop()
            try:
                with os.scandir(dossier) as entrees:
                    for e in entrees:
                        nom = e.name
                        try:
                            est_dossier = e.is_dir(follow_symlinks=False)
                        except OSError:
                            continue
                        if est_dossier:
                            if nom.lower() in IGNORES or nom.startswith((".", "$")):
                                continue
                            pile.append(e.path)
                            if extensions:
                                continue
                        elif extensions and not nom.lower().endswith(extensions):
                            continue
                        chemin = e.path + (os.sep if est_dossier else "")
                        score = noter(chemin, groupes)
                        if score:
                            try:
                                mtime = e.stat(follow_symlinks=False).st_mtime
                            except OSError:
                                mtime = 0.0
                            trouves.append((score, mtime, Path(e.path), est_dossier))
            except OSError:
                continue
    return trouves, incomplet


# ------------------------------------------------------------------ index

_CONSTRUCTION = {"fil": None, "nombre": 0, "fin": 0.0, "erreur": ""}


def index_disponible():
    """Vrai si l'index existe et n'est pas trop vieux."""
    if not INDEX.is_file():
        return False
    age_max = float(reglage("recherche.index_age_max", 24) or 24) * 3600
    return time.time() - INDEX.stat().st_mtime < age_max


def construire_index(dossiers=None):
    """Construit l'index (tache de fond). Renvoie False si une construction tourne deja."""
    fil = _CONSTRUCTION["fil"]
    if fil is not None and fil.is_alive():
        return False
    dossiers = dossiers or dossiers_prioritaires()

    def travail():
        temporaire = INDEX.with_suffix(".tmp")
        try:
            INDEX.parent.mkdir(parents=True, exist_ok=True)
            temporaire.unlink(missing_ok=True)
            base = sqlite3.connect(temporaire)
            base.execute("CREATE TABLE f (chemin TEXT, nom TEXT, parent TEXT, dossier INT, mtime REAL)")
            lot, nombre = [], 0
            for racine in dossiers:
                for chemin, sous, noms in os.walk(racine):
                    sous[:] = [s for s in sous if s.lower() not in IGNORES
                               and not s.startswith((".", "$"))]
                    parent = _norm(" ".join(Path(chemin).parts[-6:]))
                    for n, est_dossier in [(s, 1) for s in sous] + [(n, 0) for n in noms]:
                        p = os.path.join(chemin, n)
                        try:
                            mtime = os.stat(p).st_mtime
                        except OSError:
                            mtime = 0.0
                        lot.append((p, _norm(Path(n).stem if not est_dossier else n), parent,
                                    est_dossier, mtime))
                        if len(lot) >= 5000:
                            base.executemany("INSERT INTO f VALUES (?,?,?,?,?)", lot)
                            nombre += len(lot)
                            lot = []
            base.executemany("INSERT INTO f VALUES (?,?,?,?,?)", lot)
            nombre += len(lot)
            base.commit()
            base.close()
            os.replace(temporaire, INDEX)
            _CONSTRUCTION.update(nombre=nombre, fin=time.time(), erreur="")
            LOG.info("recherche: index construit, %d entrees", nombre)
        except Exception as e:
            LOG.exception("recherche: construction de l'index")
            _CONSTRUCTION.update(erreur=str(e))

    fil = threading.Thread(target=travail, name="index-fichiers", daemon=True)
    _CONSTRUCTION["fil"] = fil
    fil.start()
    return True


def _chercher_index(groupes, extensions=None):
    """Candidats de l'index : un des equivalents du mot le plus long est dans le nom ou
    le dossier parent ; le score final est calcule comme pour un parcours."""
    racines = sorted({m[:4] for g in groupes for m in g if len(m) >= 2})
    conditions = " OR ".join(["nom LIKE ? OR parent LIKE ?"] * len(racines))
    valeurs = [v for r in racines for v in (f"%{r}%", f"%{r}%")]
    base = sqlite3.connect(f"file:{INDEX}?mode=ro", uri=True)
    try:
        lignes = base.execute(f"SELECT chemin, dossier, mtime FROM f WHERE {conditions}",
                              valeurs).fetchall()
    finally:
        base.close()
    trouves = []
    for chemin, est_dossier, mtime in lignes:
        if extensions and (est_dossier or not chemin.lower().endswith(extensions)):
            continue
        score = noter(chemin + (os.sep if est_dossier else ""), groupes)
        if score and os.path.exists(chemin):
            trouves.append((score, mtime, Path(chemin), bool(est_dossier)))
    return trouves


# ------------------------------------------------------------------ recherche

# ------------------------------------------------------------------ dossier cite

_DANS = re.compile(r"\b(?:dans|sous|de|du)\s+(?:le |la |les |l |mon |ma |mes )?"
                   r"(?:dossier|repertoire|sous dossier|classeur)\s+(.+)$")


def trouver_dossier(nom, racines=None, limite_temps=3.0):
    """Le dossier dont le nom correspond le mieux (tous les mots), a n'importe quelle
    profondeur des dossiers prioritaires ; a egalite le moins profond. None sinon."""
    groupes = [[m] for m in _norm(nom).split() if m not in _VIDES or len(_norm(nom).split()) == 1]
    if not groupes:
        return None
    meilleur, debut = None, time.monotonic()
    for racine in racines or dossiers_prioritaires():
        pile = [racine]
        while pile and time.monotonic() - debut < limite_temps:
            courant = pile.pop()
            try:
                with os.scandir(courant) as entrees:
                    for e in entrees:
                        if not e.is_dir(follow_symlinks=False) or e.name.lower() in IGNORES \
                                or e.name.startswith((".", "$")):
                            continue
                        pile.append(e.path)
                        score = noter(e.path + os.sep, groupes)
                        # Tous les mots, dans le NOM du dossier (pas seulement ses parents).
                        if mots_trouves(score) == len(groupes) and score % 2 >= 0.6:
                            cle = (score, -e.path.count(os.sep))
                            if meilleur is None or cle > meilleur[0]:
                                meilleur = (cle, Path(e.path))
            except OSError:
                continue
    return meilleur[1] if meilleur else None


def extraire_dossier(demande):
    """« trouve l'avis dans le dossier Citoyennete FR » -> (dossier, « trouve l'avis »).
    Le nom du dossier peut etre suivi d'autres mots : on essaie du plus long au plus court."""
    texte = _norm(demande)
    m = _DANS.search(texte)
    if not m:
        return None, demande
    mots = m.group(1).split()
    for n in range(len(mots), 0, -1):
        dossier = trouver_dossier(" ".join(mots[:n]))
        if dossier is not None:
            reste = texte[:m.start()] + " " + " ".join(mots[n:])
            return dossier, reste.strip()
    return None, demande


def fichiers_recents(dossier, maximum=8, extensions=None):
    """Tout le contenu d'un dossier (recursif), les plus recents d'abord."""
    trouves = []
    for chemin, sous, noms in os.walk(dossier):
        sous[:] = [d for d in sous if d.lower() not in IGNORES and not d.startswith((".", "$"))]
        for n in noms:
            if extensions and not n.lower().endswith(extensions):
                continue
            f = os.path.join(chemin, n)
            try:
                trouves.append((os.stat(f).st_mtime, Path(f)))
            except OSError:
                continue
    trouves.sort(reverse=True)
    return [f for _, f in trouves[:maximum]], len(trouves)


# ------------------------------------------------------------------ recherche

def chercher(demande, extensions=None, maximum=8, dossiers=None):
    """FICHIERS dont le nom (ou le chemin) contient les mots de la demande, dans les
    dossiers prioritaires et TOUS leurs sous-dossiers : d'abord ceux qui ont le plus de
    mots, puis les plus pertinents, puis les plus recents. « dans le dossier X » limite
    la recherche a ce dossier (trouve ou qu'il soit), en profondeur. Les dossiers ne sont
    rendus que si aucun fichier ne correspond."""
    cible = None
    if dossiers is None:
        cible, demande = extraire_dossier(demande)
        if cible is not None:
            dossiers = [cible]
    groupes = mots_cles(demande)
    lieux = dossiers or dossiers_prioritaires()
    resultat = Resultat(mots=[g[0] for g in groupes], lieux=lieux, dossier_cible=cible)
    debut = time.monotonic()
    if not groupes:
        if cible is not None:                          # « que contient le dossier X »
            fichiers, resultat.total = fichiers_recents(cible, maximum, extensions)
            resultat.fichiers = [Trouve(f, 0.0) for f in fichiers]
            resultat.duree = time.monotonic() - debut
        return resultat
    if dossiers is None and index_disponible():
        trouves, resultat.source = _chercher_index(groupes, extensions), "index"
        # Ce qui vient d'arriver (Telechargements, Bureau) n'est peut-etre pas indexe :
        # ces deux dossiers sont toujours parcourus en direct (rapide).
        from core.fichiers_locaux import dossier_connu
        recents, _ = _parcourir([dossier_connu("telechargements"), dossier_connu("bureau")],
                                groupes, 1.0, extensions)
        connus = {str(t[2]).lower() for t in trouves}
        trouves += [t for t in recents if str(t[2]).lower() not in connus]
        if not trouves:                                # index incomplet : parcours direct
            limite = float(reglage("recherche.budget", 4) or 4)
            trouves, resultat.incomplet = _parcourir(lieux, groupes, limite, extensions)
            resultat.source = "index puis parcours"
    else:
        limite = float(reglage("recherche.budget", 4) or 4)
        trouves, resultat.incomplet = _parcourir(lieux, groupes, limite, extensions)
    resultat.duree = time.monotonic() - debut
    fichiers = [t for t in trouves if not t[3]]
    if not fichiers:                                   # seulement des dossiers : on le dit
        fichiers = [t for t in trouves if t[3]]
        resultat.seulement_dossiers = bool(fichiers)
    # Le plus de mots trouves, puis la qualite, puis le plus recent.
    fichiers.sort(key=lambda t: (-mots_trouves(t[0]), -round(t[0], 3), -t[1]))
    if fichiers:
        complets = [t for t in fichiers if mots_trouves(t[0]) == len(groupes)]
        resultat.total = len(complets) or len(fichiers)
        if len(complets) >= maximum:
            fichiers = complets
    resultat.fichiers = [Trouve(chemin, score, dossier) for score, _, chemin, dossier
                         in fichiers[:maximum]]
    LOG.info("recherche: %r -> %d resultat(s) en %.2f s (%s%s)", demande, resultat.total,
             resultat.duree, resultat.source, ", incomplet" if resultat.incomplet else "")
    return resultat
