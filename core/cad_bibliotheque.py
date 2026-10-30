"""CAO : pieces simples conçues par Jarvis, objets complexes cherches dans une bibliotheque.

Un petit modele local sait concevoir une vis, une equerre ou une plaque, pas un moteur
quatre temps. Pour un objet complexe, Jarvis ne tente donc pas de le modeliser : il
ouvre la recherche GrabCAD (termes anglais) dans le navigateur, l'utilisateur telecharge
un modele, puis Jarvis l'affiche dans l'apercu 3D (vue eclatee comprise).

  classer(description)        -> "simple" | "complexe" | "doute"
  termes_recherche(demande)   -> "four stroke engine"
  url_grabcad(termes)         -> https://grabcad.com/library?query=four+stroke+engine
  trouver_telechargement(nom) -> le fichier STEP/STL (ou zip) le plus pertinent
  extraire_modele(fichier, d) -> copie le STEP/STL (sorti du zip si besoin) dans d
"""
import logging
import re
import shutil
import struct
import time
import zipfile
from pathlib import Path
from urllib.parse import quote_plus

from core.config import reglage
from core.util import sans_accents

LOG = logging.getLogger("jarvis.cad")

QUESTION_DOUTE = ("C'est une pièce simple à concevoir, ou un objet complexe que je vais "
                  "chercher dans une bibliothèque ?")

# Mots (sans accents) qui designent l'objet demande. Le PREMIER qui apparait dans la
# phrase decide : « un support de moteur » est un support (simple), « un moteur avec
# son support » est un moteur (complexe). Les expressions longues passent avant les
# mots qu'elles contiennent (« boite de vitesses » avant « boite »).
SIMPLES = (
    "vis", "boulon", "ecrou", "rondelle", "goujon", "rivet", "tige filetee", "visserie",
    "support", "equerre", "corniere", "plaque", "platine", "entretoise", "bride", "cale",
    "bague", "axe", "piece", "boitier", "boite", "capot", "couvercle", "poulie", "pignon",
    "engrenage", "roue dentee", "bouchon", "adaptateur", "cube", "cylindre", "tube",
    "profile", "manchon", "charniere", "crochet", "poignee", "clip", "attache", "raccord",
    "fixation", "embout", "came", "levier", "ressort", "joint", "coude", "patte", "gabarit",
    "entretoise", "rail", "glissiere", "butee", "palier", "flasque", "disque", "anneau",
    "microcontrolleur", "microcontroleur", "circuit integre", "composant electronique",
    "roulement a rouleaux coniques", "roulement a rouleau conique", "roulement conique",
    "roulement a rouleaux", "roulement a rouleau", "roulement a billes", "roulement",
)
COMPLEXES = (
    "moteur", "mecanisme", "reducteur", "boite de vitesses", "boite de vitesse",
    "transmission", "differentiel", "helicoptere", "avion", "drone", "robot",
    "bras robotique", "main robotique", "pince robotique", "voiture", "vehicule", "moto",
    "velo", "camion", "tracteur", "prothese", "exosquelette", "orthese", "machine",
    "imprimante", "turbine", "turboreacteur", "reacteur", "pompe", "compresseur",
    "structure", "chassis", "pont", "grue", "train", "montre", "horloge", "pcb",
    "carte electronique", "circuit imprime", "assemblage", "systeme", "ensemble",
    "dispositif", "appareil", "suspension", "vanne", "verin", "convoyeur", "fraiseuse",
    "perceuse", "tour a metaux", "eolienne", "bateau", "fusee", "satellite", "batiment",
    "manipulateur", "cardan", "embrayage", "frein", "etrier", "carburateur", "maquette",
    "mecanique complete", "station", "scanner", "telescope", "microscope", "camera",
    # Modeles organiques, anatomiques, figurines et objets complexes de bibliotheque
    "coeur humain", "coeur", "organe", "poumon", "cerveau", "squelette", "crane", "os",
    "figurine", "personnage", "avatar", "statue", "sculpture", "buste", "animal",
    "dinosaure", "arme", "fusil", "epee", "bouclier", "casque", "armure", "masque",
    "guitare", "violon", "piano", "meuble", "chaise", "table", "fauteuil",
)

# Secours hors modele de langage : traduction mot a mot des termes courants.
LEXIQUE = {
    "moteur": "engine", "quatre": "four", "temps": "stroke", "deux": "two",
    "electrique": "electric", "pas pas": "stepper motor", "reducteur": "gearbox",
    "boite vitesses": "gearbox", "boite vitesse": "gearbox", "engrenage": "gear", "engrenages": "gears",
    "helicoptere": "helicopter", "avion": "airplane", "drone": "drone", "robot": "robot",
    "bras": "arm", "robotique": "robotic", "main": "hand", "pince": "gripper",
    "voiture": "car", "moto": "motorcycle", "velo": "bicycle", "camion": "truck",
    "prothese": "prosthesis", "myoelectrique": "myoelectric", "exosquelette": "exoskeleton",
    "imprimante": "printer", "3d": "3d", "turbine": "turbine", "pompe": "pump",
    "compresseur": "compressor", "suspension": "suspension", "vanne": "valve",
    "verin": "cylinder", "pneumatique": "pneumatic", "hydraulique": "hydraulic",
    "eolienne": "wind turbine", "bateau": "boat", "fusee": "rocket", "montre": "watch",
    "horloge": "clock", "mecanisme": "mechanism", "transmission": "transmission",
    "differentiel": "differential", "embrayage": "clutch", "frein": "brake",
    "carburateur": "carburetor", "chassis": "chassis", "pont": "bridge", "grue": "crane",
    "carte": "board", "electronique": "electronic", "machine": "machine", "axes": "axis",
    "six": "6", "cinq": "5", "trois": "3", "jet": "jet", "turboreacteur": "turbojet",
    "v8": "v8", "v6": "v6", "cylindres": "cylinder", "piston": "piston", "bielle": "connecting rod",
    "vilebrequin": "crankshaft", "convoyeur": "conveyor", "cardan": "universal joint",
    # Modeles organiques / anatomie / bibliotheque
    "coeur humain": "human heart", "coeur": "heart", "humain": "human",
    "poumon": "lung", "cerveau": "brain", "squelette": "skeleton", "crane": "skull",
    "figurine": "figure", "casque": "helmet", "armure": "armor", "statue": "statue",
    "dinosaure": "dinosaur", "guitare": "guitar",
}
_VIDES = {"un", "une", "le", "la", "les", "des", "du", "de", "d", "l", "a", "au", "aux", "et",
          "en", "pour", "avec", "sur", "mon", "ma", "mes", "moi", "me", "m", "modele", "modeles",
          "3d", "fichier", "objet", "concois", "concevoir", "modelise", "modeliser", "cree",
          "creer", "dessine", "fais", "trouve", "cherche", "chercher", "grabcad", "jarvis",
          "hey", "bibliotheque", "s", "il", "te", "plait", "stp", "telecharger", "tu", "peux",
          "voudrais", "veux", "que", "j", "aimerais", "complet", "complete"}

# Formats CAO (convertis en maillage dans le conteneur, pieces nommees) puis formats
# maillés (lus directement, core/maillages.py).
FORMATS_CAO = {".step": "step", ".stp": "step", ".iges": "iges", ".igs": "iges",
               ".brep": "brep", ".brp": "brep"}
FORMATS_MAILLAGE = (".stl", ".obj", ".ply", ".off")
EXTENSIONS = tuple(FORMATS_CAO) + FORMATS_MAILLAGE
# Priorite a nom egal : un fichier CAO (assemblage, pieces nommees) avant un maillage.
_PRIORITE = {".step": 4, ".stp": 4, ".zip": 3, ".iges": 3, ".igs": 3, ".brep": 3, ".brp": 3}
# Formats natifs fermes : aucun lecteur libre. On explique comment exporter.
PROPRIETAIRES = {
    ".sldprt": "SolidWorks", ".sldasm": "SolidWorks", ".slddrw": "SolidWorks",
    ".ipt": "Inventor", ".iam": "Inventor", ".catpart": "CATIA", ".catproduct": "CATIA",
    ".f3d": "Fusion 360", ".f3z": "Fusion 360", ".prt": "Creo ou NX", ".asm": "Creo",
    ".x_t": "Parasolid", ".x_b": "Parasolid", ".par": "Solid Edge", ".psm": "Solid Edge",
    ".skp": "SketchUp", ".blend": "Blender", ".3dm": "Rhino", ".fcstd": "FreeCAD",
}
# Formats ouverts que l'apercu ne lit pas encore (chargeurs Three.js non installes).
NON_GERES = (".glb", ".gltf", ".3mf", ".fbx", ".dae", ".3ds", ".amf", ".wrl", ".dxf", ".dwg")
TAILLE_MAX = 600 * 1024 * 1024           # 600 Mo : au-dela, l'apercu serait inutilisable


def _texte(description):
    return " " + " ".join(re.sub(r"[^a-z0-9]+", " ", sans_accents(str(description).lower())).split()) + " "


def _premier(texte, mots):
    """(position, -longueur) de la premiere occurrence d'un des mots, ou None."""
    meilleur = None
    for mot in mots:
        for forme in (mot, mot + "s", mot + "x"):
            i = texte.find(f" {forme} ")
            if i >= 0 and (meilleur is None or (i, -len(forme)) < meilleur):
                meilleur = (i, -len(forme))
    return meilleur


def classer(description):
    """« simple », « complexe » ou « doute » selon l'objet nomme EN PREMIER."""
    texte = _texte(description)
    simple, complexe = _premier(texte, SIMPLES), _premier(texte, COMPLEXES)
    if simple and complexe:
        return "simple" if simple < complexe else "complexe"
    if complexe:
        return "complexe"
    if simple:
        return "simple"
    # Aucun objet reconnu : des cotes precises signent une piece a concevoir.
    if len(re.findall(r"\d+(?:[.,]\d+)?\s*(?:mm|millimetres?|cm)\b", texte)) >= 2:
        return "simple"
    return "doute"


def _mots_utiles(description):
    return [m for m in _texte(description).split() if m not in _VIDES]


def _traduire_lexique(description):
    texte = " ".join(_mots_utiles(description))
    for fr in sorted((k for k in LEXIQUE if " " in k), key=len, reverse=True):
        texte = texte.replace(fr, LEXIQUE[fr])
    mots = [LEXIQUE.get(m, m) for m in texte.split()]
    # « moteur quatre temps » -> « engine four stroke » : l'anglais met le nom a la fin.
    if mots and mots[0] in ("engine", "arm", "gearbox", "motor") and len(mots) > 1:
        mots = mots[1:] + mots[:1]
    return " ".join(mots[:6])


_SYSTEME_TRADUCTION = (
    "Tu traduis une demande d'objet 3D en mots-cles de recherche ANGLAIS pour la "
    "bibliotheque de modeles CAO GrabCAD. Reponds UNIQUEMENT par 2 a 5 mots anglais en "
    "minuscules, sans ponctuation ni phrase. Traduis seulement ce qui est demande : "
    "n'ajoute aucun mot absent de la demande. Exemples :\n"
    "moteur quatre temps -> four stroke engine\n"
    "boite de vitesses manuelle 5 rapports -> 5 speed manual gearbox\n"
    "bras robotique 6 axes -> 6 axis robotic arm\n"
    "prothese de genou -> knee prosthesis\n"
    "helicoptere radiocommande -> rc helicopter")


def termes_recherche(description):
    """Termes anglais pour la recherche GrabCAD (modele de langage, sinon lexique)."""
    utiles = " ".join(_mots_utiles(description))
    if not utiles:
        return ""
    try:
        from core import llm
        fournisseur = llm.llm()
        if hasattr(fournisseur, "disponible") and not fournisseur.disponible():
            return _traduire_lexique(description)
        reponse = fournisseur.repondre(_SYSTEME_TRADUCTION,
                                     [{"role": "user", "content": utiles}], [])
        texte = " ".join(getattr(b, "text", "") or "" for b in reponse.content
                         if getattr(b, "type", None) == "text")
        texte = texte.strip().splitlines()[-1] if texte.strip() else ""
        texte = texte.split("->")[-1].strip().lower().strip(" .\"'")
        if re.fullmatch(r"[a-z0-9][a-z0-9 \-]{1,58}", texte) and len(texte.split()) <= 6:
            return texte
        LOG.info("cad: traduction rejetee (%r), repli sur le lexique", texte[:80])
    except Exception:
        LOG.exception("cad: traduction des termes de recherche")
    return _traduire_lexique(description)


def url_grabcad(termes):
    return "https://grabcad.com/library?query=" + quote_plus(str(termes).strip())


# ------------------------------------------------------------------ telechargements

def dossier_telechargements():
    """Dossier Telechargements (reglage cad.dossier_telechargements, sinon celui de
    Windows, meme deplace, sinon ~/Downloads)."""
    regle = str(reglage("cad.dossier_telechargements", "") or "").strip()
    if regle:
        return Path(regle).expanduser()
    try:
        import ctypes
        from ctypes import wintypes
        import uuid

        class GUID(ctypes.Structure):
            _fields_ = [("d1", wintypes.DWORD), ("d2", wintypes.WORD),
                        ("d3", wintypes.WORD), ("d4", ctypes.c_ubyte * 8)]
        u = uuid.UUID("374DE290-123F-4565-9164-39C4925E467B")    # FOLDERID_Downloads
        guid = GUID(u.time_low, u.time_mid, u.time_hi_version,
                    (ctypes.c_ubyte * 8).from_buffer_copy(u.bytes[8:]))
        chemin = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None,
                                                      ctypes.byref(chemin)) == 0:
            resultat = Path(chemin.value)
            ctypes.windll.ole32.CoTaskMemFree(chemin)
            return resultat
    except Exception:
        pass
    return Path.home() / "Downloads"


def _zip_contient_modele(chemin):
    try:
        with zipfile.ZipFile(chemin) as z:
            return any(n.lower().endswith(EXTENSIONS) for n in z.namelist())
    except Exception:
        return False


def _zip_proprietaire(chemin):
    """Logiciel du format natif contenu dans un zip (« SolidWorks »), ou ""."""
    try:
        with zipfile.ZipFile(chemin) as z:
            for n in z.namelist():
                logiciel = PROPRIETAIRES.get(Path(n).suffix.lower())
                if logiciel:
                    return logiciel
    except Exception:
        pass
    return ""


def explication_format(fichier):
    """Pourquoi ce fichier ne s'affiche pas et quoi faire, ou "" s'il est lisible."""
    fichier = Path(fichier)
    ext = fichier.suffix.lower()
    logiciel = PROPRIETAIRES.get(ext) or (_zip_proprietaire(fichier) if ext == ".zip" else "")
    if logiciel and not (ext == ".zip" and _zip_contient_modele(fichier)):
        return (f"{fichier.name} est au format natif de {logiciel}, que personne d'autre ne sait "
                f"lire. Exporte-le en STEP depuis {logiciel} (Fichier, Enregistrer sous, STEP "
                "AP214), ou telecharge la version STEP sur GrabCAD.")
    if ext in NON_GERES:
        return (f"Le format {ext[1:].upper()} n'est pas encore lu par l'apercu. Formats lus : "
                "STEP, IGES, BREP, STL, OBJ, PLY, OFF.")
    return ""


def chemin_dans_texte(texte):
    """Chemin de fichier ou de dossier cite dans la demande (« C:\\...\\moteur.step »,
    entre guillemets ou non), s'il existe ; sinon None."""
    texte = str(texte or "")
    for m in re.finditer(r"[\"«]\s*([A-Za-z]:[\\/][^\"»]+?|~[\\/][^\"»]+?)\s*[\"»]"
                         r"|([A-Za-z]:[\\/][^\r\n\"«»]+|~[\\/][^\r\n\"«»]+)", texte):
        brut = (m.group(1) or m.group(2)).strip().rstrip(".,;!?")
        chemin = Path(brut).expanduser()
        # Sans guillemets, la phrase peut continuer apres le chemin : on raccourcit.
        while not chemin.exists() and " " in str(chemin):
            chemin = Path(str(chemin).rsplit(" ", 1)[0].rstrip(".,;!?"))
        if chemin.exists():
            return chemin
    return None


def candidats(dossier=None):
    """Fichiers 3D (STEP/STL, ou zip qui en contient) du dossier et de ses sous-dossiers
    directs, du plus recent au plus ancien."""
    dossier = Path(dossier or dossier_telechargements())
    if not dossier.is_dir():
        return []
    fichiers = []
    for niveau in (dossier.glob("*"), dossier.glob("*/*")):
        for f in niveau:
            try:
                if not f.is_file():
                    continue
                nom = f.name.lower()
                if nom.endswith(EXTENSIONS) or (nom.endswith(".zip") and (
                        _zip_contient_modele(f) or _zip_proprietaire(f))) \
                        or nom.endswith(tuple(PROPRIETAIRES)) or nom.endswith(NON_GERES):
                    fichiers.append(f)
            except OSError:
                continue
    return sorted(fichiers, key=lambda f: f.stat().st_mtime, reverse=True)


def trouver_telechargement(nom="", dossier=None):
    """Le fichier qui correspond le mieux a `nom` (mots du nom de fichier, francais ou
    traduits), sinon le plus recent. None s'il n'y en a aucun."""
    fichiers = candidats(dossier)
    lisibles = [f for f in fichiers if not explication_format(f)]
    fichiers = lisibles + [f for f in fichiers if f not in lisibles]   # natifs en dernier
    demande = set(_mots_utiles(nom))
    if "stl" in demande:                        # format nomme : seulement ces fichiers
        fichiers = [f for f in fichiers if f.suffix.lower() == ".stl"] or fichiers
    elif demande & {"step", "stp"}:
        fichiers = [f for f in fichiers if f.suffix.lower() != ".stl"] or fichiers
    if not fichiers:
        return None
    ignores = {"step", "stp", "stl", "telecharge", "telechargee", "telecharges",
               "telechargement", "dernier", "derniere", "affiche", "ouvre", "charge", "montre", "zip"}
    dits = [m for m in _mots_utiles(nom) if m not in ignores]      # dans l'ordre de la phrase
    if not dits:
        return fichiers[0]
    # Les noms GrabCAD sont en anglais : on cherche aussi la traduction des mots dits.
    mots = set(dits) | set(_traduire_lexique(" ".join(dits)).split())

    def score(f):
        nom_fichier = set(re.sub(r"[^a-z0-9]+", " ", sans_accents(f.stem.lower())).split())
        # Mots trouves, puis lisible avant natif, CAO avant maillage, nom le plus court
        # (« 4 Stroke Engine.STEP » avant « 4 Stroke Engine - Piston ring-7.STL »).
        return (len(mots & nom_fichier), not explication_format(f),
                _PRIORITE.get(f.suffix.lower(), 1), -len(nom_fichier - mots))
    meilleur = max(fichiers, key=score)               # max garde le plus recent a egalite
    return meilleur if score(meilleur)[0] else fichiers[0]


def _nom_source(ext):
    """Nom fixe de la copie de travail : source.step / .iges / .brep, ou source.stl..."""
    return "source." + FORMATS_CAO.get(ext, ext.lstrip("."))


def extraire_modele(fichier, destination):
    """Copie le modele dans `destination` sous un nom fixe (source.step, source.obj... ;
    d'un zip, seul le membre choisi est lu, jamais un chemin de l'archive).
    Renvoie (chemin, nom d'origine). Leve ValueError avec un message clair."""
    fichier, destination = Path(fichier), Path(destination)
    explication = explication_format(fichier)
    if explication:
        raise ValueError(explication)
    destination.mkdir(parents=True, exist_ok=True)
    if fichier.suffix.lower() == ".zip":
        with zipfile.ZipFile(fichier) as z:
            membres = [m for m in z.infolist() if m.filename.lower().endswith(EXTENSIONS)
                       and not m.is_dir()]
            if not membres:
                raise ValueError(f"L'archive {fichier.name} ne contient aucun fichier 3D lisible.")
            # Un fichier CAO (assemblage, pieces nommees) avant un maillage ; le plus gros
            # d'abord (l'assemblage complet plutot qu'une piece isolee).
            membres.sort(key=lambda m: (-_PRIORITE.get(Path(m.filename).suffix.lower(), 1),
                                        -m.file_size))
            choix = membres[0]
            if choix.file_size > TAILLE_MAX:
                raise ValueError(f"{Path(choix.filename).name} est trop gros pour l'apercu.")
            cible = destination / _nom_source(Path(choix.filename).suffix.lower())
            with z.open(choix) as entree, open(cible, "wb") as sortie:
                shutil.copyfileobj(entree, sortie, 1024 * 1024)
            return cible, Path(choix.filename).name
    if fichier.suffix.lower() not in EXTENSIONS:
        raise ValueError(f"{fichier.name} n'est pas un fichier 3D que je sais lire (STEP, IGES, "
                         "BREP, STL, OBJ, PLY, OFF).")
    if fichier.stat().st_size > TAILLE_MAX:
        raise ValueError(f"{fichier.name} est trop gros pour l'apercu.")
    cible = destination / _nom_source(fichier.suffix.lower())
    shutil.copyfile(fichier, cible)
    return cible, fichier.name


def dimensions_stl(chemin):
    """[dx, dy, dz] d'un STL binaire ou texte (mm), ou None."""
    donnees = Path(chemin).read_bytes()
    mini, maxi = [float("inf")] * 3, [float("-inf")] * 3
    n = struct.unpack_from("<I", donnees, 80)[0] if len(donnees) >= 84 else 0
    if n and len(donnees) == 84 + 50 * n:                       # binaire
        for i in range(n):
            v = struct.unpack_from("<9f", donnees, 84 + 50 * i + 12)
            for k in range(9):
                axe = k % 3
                mini[axe] = min(mini[axe], v[k])
                maxi[axe] = max(maxi[axe], v[k])
    else:                                                     # texte
        for m in re.finditer(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", donnees):
            for axe in range(3):
                x = float(m.group(axe + 1))
                mini[axe], maxi[axe] = min(mini[axe], x), max(maxi[axe], x)
    if mini[0] == float("inf"):
        return None
    return [round(maxi[i] - mini[i], 1) for i in range(3)]


def recent(t, delai):
    return bool(t) and time.time() - t < delai
