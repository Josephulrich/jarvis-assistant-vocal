"""CAO par la voix : description -> script CadQuery -> apercu 3D -> validation -> STEP.

Deroulement :
  1. concevoir_piece(description) : le modele de langage ecrit un script CadQuery.
  2. Le script tourne dans un conteneur Docker isole (sans reseau, lecture seule,
     sans privileges). En cas d'erreur, le message est renvoye au modele qui corrige
     (boucle ecris -> lance -> repare, cad.tentatives essais au plus).
  3. Le conteneur produit un STL d'apercu, affiche par web/hud_cad.html (Three.js)
     dans une fenetre dediee : http://127.0.0.1:8770/cad
  4. modifier_piece(instruction) relance la boucle a partir du script courant.
  5. valider_piece() (a la voix ou par le bouton de la page) exporte le STEP final
     dans output/cad/, avec le script CadQuery a cote.

La generation tourne en tache de fond : Jarvis repond tout de suite, ouvre la
fenetre d'apercu (qui affiche la progression) et annonce le resultat a voix haute.

Ajouter un format final (ex. STL) : l'ajouter a FORMATS ci-dessous et a EXPORTEURS
dans docker/cad/executer.py, puis a cad.formats dans config.yaml.

Config (config.yaml, section cad) : image, modele_ollama, tentatives, timeout,
dossier, formats. Voir config.example.yaml.
"""
import ast
import json
import logging
import re
import shutil
import subprocess
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

from core.config import OLLAMA_DEFAUT, adresse_locale, reglage
from core.registre import outil
from core.util import sans_accents

LOG = logging.getLogger("jarvis.cad")

RACINE = Path(__file__).resolve().parent.parent
EXECUTEUR = RACINE / "docker" / "cad" / "executer.py"
FORMATS = ("step", "stl")          # formats finaux geres par executer.py

# ------------------------------------------------------------------ consigne modele

SYSTEME_CAD = """Tu ecris des scripts CadQuery (Python) qui modelisent des pieces mecaniques.

Regles strictes :
- Reponds UNIQUEMENT par un bloc ```python ... ```, sans aucune explication autour.
- CadQuery est deja importe sous le nom `cq`. Tu peux ajouter `import math`. Aucun autre
  import, aucune lecture ni ecriture de fichier, aucun print.
- Unites : millimetres. Le solide final va dans une variable `result` (un cq.Workplane).
- Commence par des variables nommees pour chaque cote (longueur, epaisseur, diametre...).
- Si une dimension manque, choisis une valeur raisonnable et note-la en commentaire.
- Utilise des operations robustes : box, circle/rect + extrude, hole, cboreHole, shell,
  union, cut. N'ajoute AUCUN conge (fillet) ni chanfrein (chamfer) sauf s'ils sont
  explicitement demandes : ils font souvent echouer la geometrie.
- Reprends exactement les dimensions demandees, pas celles des modeles ci-dessous.

Modeles d'operations (a adapter, ne pas recopier tels quels) :
```python
# Plaque L x l x e percee de 4 trous de diametre d a m mm des bords, + trou central D
plaque = cq.Workplane("XY").box(L, l, e)
plaque = plaque.faces(">Z").workplane().rect(L - 2 * m, l - 2 * m, forConstruction=True).vertices().hole(d)
plaque = plaque.faces(">Z").workplane().hole(D)

# Boite creuse ouverte en haut, parois de p mm
boite = cq.Workplane("XY").box(L, l, h).faces(">Z").shell(-p)

# Cylindre de rayon r et hauteur h, perce d'un trou axial de diametre d
cylindre = cq.Workplane("XY").circle(r).extrude(h).faces(">Z").workplane().hole(d)

# Percer verticalement des points precis (coordonnees globales X, Y) de la face du dessus
piece = piece.faces(">Z").workplane(centerOption="ProjectedOrigin").pushPoints([(x1, y1), (x2, y2)]).hole(d)

```

Exemple complet — « une equerre de 50 mm, 30 mm de large, 5 mm d'epaisseur, avec deux trous
de 5 mm dans l'aile verticale » :
```python
L = 50   # longueur de la semelle horizontale
H = 50   # hauteur de l'aile verticale (= L quand un seul cote est donne)
l = 30   # largeur commune
e = 5    # epaisseur
d = 5    # diametre des trous
semelle = cq.Workplane("XY").box(L, l, e, centered=(False, True, False))
aile = cq.Workplane("XY").box(e, l, H, centered=(False, True, False))
result = semelle.union(aile)
# Trous horizontaux dans l'aile verticale : cylindres d'axe X retires a chaque hauteur z
for z in (H * 0.4, H * 0.75):
    result = result.cut(cq.Workplane("YZ").center(0, z).circle(d / 2).extrude(e))
```

Visserie : trou de passage pour une vis M3 = 3.4 mm, M4 = 4.5 mm, M5 = 5.5 mm, M6 = 6.6 mm,
M8 = 9 mm (sauf si l'utilisateur donne un diametre precis)."""

# Conseils ajoutes au message d'erreur renvoye au modele, pour les erreurs
# OpenCascade classiques qu'un petit modele ne sait pas interpreter seul.
_CONSEILS = (
    (("fillet", "chfi3d", "chamfer"),
     "Supprime tous les fillet() et chamfer() : ils ne sont pas necessaires."),
    (("command not done", "brep_api"),
     "Une operation booleenne ou un conge a echoue : simplifie, supprime les fillet/chamfer, "
     "verifie que les solides se touchent vraiment."),
    (("no pending wires", "pending wires"),
     "Il faut une esquisse fermee (rect, circle, polyline().close()) avant extrude()."),
    (("cannot find a solid", "no solid", "aucun solide"),
     "Le resultat doit etre un solide : termine par extrude(), box() ou une union de solides."),
    (("nameerror",),
     "Une variable n'est pas definie : declare toutes les dimensions au debut du script."),
)


def conseil(erreur):
    """Indice de correction pour une erreur connue, ou chaine vide."""
    bas = (erreur or "").lower()
    return " ".join(texte for motifs, texte in _CONSEILS if any(m in bas for m in motifs))

# ------------------------------------------------------------------ etat partage

_VERROU = threading.Lock()
_ETAT = {
    "version": 0,            # incremente a chaque nouvel apercu (la page recharge le STL)
    "statut": "vide",        # vide | generation | pret | erreur | export | exporte
    "description": "",
    "message": "",
    "tentative": 0,
    "tentatives": 0,
    "infos": None,           # dimensions, volume, pieces... calcules dans le conteneur
    "fichiers": [],          # chemins exportes (relatifs au projet)
    "mode": "piece",         # piece (script CadQuery) | assemblage (nomenclature de composants)
    "vue": {"eclate": 0.0, "axe": "tout", "version": 0},   # vue eclatee pilotee a la voix
    "commande": {"action": "", "version": 0},   # « tourne a gauche », « vue de dessus »...
    "attente_validation": 0.0,   # instant ou Jarvis a demande « tu valides ? » (0 = non)
    "source": "",            # mode import : nom du fichier telecharge affiche
}
# Demande en suspens apres « piece simple ou objet complexe ? » : {"description", "t"}.
_DOUTE = {"description": "", "t": 0.0}
DELAI_DOUTE = 180
# Duree pendant laquelle un simple « oui » / « non » repond a « tu valides ? ».
DELAI_VALIDATION = 600
_SCRIPT = {"code": "", "travail": None, "nomenclature": None}
_TACHE = {"fil": None}


def _maj(**champs):
    with _VERROU:
        _ETAT.update(champs)


def etat_public():
    """Etat lu par la page d'apercu (/api/cad/etat). Aucune donnee sensible."""
    with _VERROU:
        return json.loads(json.dumps(_ETAT))


def chemin_apercu(numero=None):
    """STL de l'apercu courant (global, ou d'un composant numero N), ou None."""
    travail = _SCRIPT["travail"]
    if travail is None:
        return None
    nom = "apercu.stl" if numero is None else f"apercu_{int(numero)}.stl"
    chemin = Path(travail) / nom
    return chemin if chemin.is_file() else None


# ------------------------------------------------------------------ reglages

def _image():
    return str(reglage("cad.image", "jarvis-cadquery") or "jarvis-cadquery")


def _tentatives():
    return max(1, min(int(reglage("cad.tentatives", 3) or 3), 6))


def _timeout():
    return max(20, min(int(reglage("cad.timeout", 120) or 120), 600))


def _dossier_sortie():
    brut = Path(str(reglage("cad.dossier", "output/cad") or "output/cad"))
    return brut if brut.is_absolute() else RACINE / brut


def _formats():
    voulus = reglage("cad.formats", ["step"]) or ["step"]
    if isinstance(voulus, str):
        voulus = [voulus]
    formats = [str(f).lower().strip() for f in voulus if str(f).lower().strip() in FORMATS]
    return formats or ["step"]


# ------------------------------------------------------------------ code genere

def extraire_code(texte):
    """Code Python d'une reponse du modele (bloc ```python``` sinon texte brut)."""
    texte = str(texte or "")
    blocs = re.findall(r"```(?:python|py)?\s*\n(.*?)```", texte, re.S | re.I)
    code = max(blocs, key=len) if blocs else texte
    # Les imports de CadQuery sont fournis par l'executeur ; on les retire s'ils sont la.
    lignes = [l for l in code.strip().splitlines()
              if not re.match(r"\s*(import cadquery|from cadquery import)", l)]
    return "\n".join(lignes).strip() + "\n"


_IMPORTS_PERMIS = {"math", "cadquery"}
_APPELS_INTERDITS = {"open", "exec", "eval", "compile", "__import__", "input",
                     "globals", "locals", "vars", "breakpoint", "getattr", "setattr",
                     "delattr", "help", "exit", "quit"}


def verifier_code(code):
    """Controle statique avant Docker (defense en profondeur, et erreurs plus claires
    pour le modele). Leve ValueError avec un message a renvoyer au modele."""
    try:
        arbre = ast.parse(code, filename="piece.py")
    except SyntaxError as e:
        raise ValueError(f"Erreur de syntaxe ligne {e.lineno} : {e.msg}") from None
    for noeud in ast.walk(arbre):
        if isinstance(noeud, ast.Import):
            for alias in noeud.names:
                if alias.name.split(".")[0] not in _IMPORTS_PERMIS:
                    raise ValueError(f"Import interdit : {alias.name}. Seul `math` est permis.")
        elif isinstance(noeud, ast.ImportFrom):
            if (noeud.module or "").split(".")[0] not in _IMPORTS_PERMIS:
                raise ValueError(f"Import interdit : {noeud.module}. Seul `math` est permis.")
        elif isinstance(noeud, ast.Call) and isinstance(noeud.func, ast.Name) \
                and noeud.func.id in _APPELS_INTERDITS:
            raise ValueError(f"Appel interdit : {noeud.func.id}().")
        elif isinstance(noeud, ast.Attribute) and noeud.attr.startswith("__"):
            raise ValueError(f"Attribut interdit : {noeud.attr}.")
    if not any(isinstance(n, ast.Name) and n.id == "result" and isinstance(n.ctx, ast.Store)
               for n in ast.walk(arbre)):
        raise ValueError("Le script doit affecter le solide final a la variable `result`.")


# ------------------------------------------------------------------ Docker

def _chemin_docker(chemin):
    """Chemin hote tel que Docker l'attend (Windows : C:\\...)."""
    return str(Path(chemin).resolve())


def commande_docker(travail, mode, formats=(), nom=None):
    """Ligne de commande du conteneur isole. Rien d'autre que /work n'est inscriptible."""
    return [
        "docker", "run", "--rm",
        "--name", nom or f"jarvis-cad-{uuid.uuid4().hex[:8]}",
        "--network", "none",                      # aucun acces reseau
        "--read-only",                            # systeme de fichiers en lecture seule...
        "--tmpfs", "/tmp:rw,size=256m",           # ...sauf un /tmp jetable
        "-e", "HOME=/tmp",
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--pids-limit", "256",
        "--memory", "2g",
        "--cpus", "2",
        "-v", f"{_chemin_docker(travail)}:/work",
        "-v", f"{_chemin_docker(EXECUTEUR)}:/app/executer.py:ro",
        "--entrypoint", "python",
        _image(),
        "/app/executer.py", mode, *formats,
    ]


def docker_pret():
    """(True, '') si Docker repond et que l'image existe, sinon (False, explication)."""
    if shutil.which("docker") is None:
        return False, "Docker n'est pas installe sur ce PC."
    try:
        r = subprocess.run(["docker", "image", "inspect", _image()], capture_output=True,
                           timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception:
        return False, "Docker ne repond pas : lance Docker Desktop."
    if r.returncode != 0:
        if b"daemon" in (r.stderr or b"").lower() or b"pipe" in (r.stderr or b"").lower():
            return False, "Docker Desktop n'est pas demarre."
        return False, (f"L'image {_image()} est absente : construis-la avec "
                       "docker build -t jarvis-cadquery docker/cad")
    return True, ""


def executer_dans_docker(travail, code, mode="apercu", formats=(), delai=None):
    """Ecrit piece.py dans `travail` et l'execute dans le conteneur.
    Renvoie (ok, message_erreur)."""
    delai = delai or _timeout()
    travail = Path(travail)
    travail.mkdir(parents=True, exist_ok=True)
    (travail / "piece.py").write_text(code, encoding="utf-8")
    nom = f"jarvis-cad-{uuid.uuid4().hex[:8]}"
    try:
        r = subprocess.run(commande_docker(travail, mode, formats, nom=nom),
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=delai,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        subprocess.run(["docker", "kill", nom], capture_output=True, timeout=20)
        return False, f"Le traitement a depasse {delai} s (forme trop lourde ?)."
    if r.returncode == 0:
        return True, ""
    message = (r.stderr or r.stdout or "").strip()
    return False, message[-1500:] or f"Echec du conteneur (code {r.returncode})."


# ------------------------------------------------------------------ modele de langage

def _modele_local(assemblage=False):
    """Modele Ollama de la CAO en mode local, ou "" (alors : le modele actif de Jarvis).
    cad.modele_ollama ecrit le CadQuery (un modele de code) ; cad.modele_assemblage
    etablit les nomenclatures (un generaliste, meilleur en connaissances techniques)."""
    from core.routage import mode_actuel
    modele = str(reglage("cad.modele_ollama", "") or "").strip()
    if assemblage:
        modele = str(reglage("cad.modele_assemblage", "") or "").strip() or modele
    return modele if mode_actuel() == "local" else ""


def _hote_ollama():
    return adresse_locale(reglage("ollama.hote", OLLAMA_DEFAUT))


def liberer_vram(garder):
    """Decharge d'Ollama les modeles autres que `garder`. Sur une carte de 8 Go, le
    modele de conversation + celui de la CAO + Whisper ne tiennent pas ensemble :
    Ollama deborde alors sur le processeur et chaque reponse prend plusieurs minutes.
    Le modele de conversation se recharge tout seul (quelques secondes) au besoin."""
    import requests
    try:
        charges = requests.get(f"{_hote_ollama()}/api/ps", timeout=3).json().get("models") or []
    except Exception:
        return []
    liberes = []
    for m in charges:
        nom = m.get("name") or m.get("model")
        if nom and nom != garder:
            try:
                requests.post(f"{_hote_ollama()}/api/generate",
                              json={"model": nom, "keep_alive": 0}, timeout=15)
                liberes.append(nom)
            except Exception:
                LOG.warning("cad: impossible de decharger %s", nom)
    if liberes:
        LOG.info("cad: memoire graphique liberee (%s) pour %s", ", ".join(liberes), garder)
    return liberes


def _demander_ollama(modele, systeme, historique, json_seul=False):
    """Appel direct a Ollama pour la CAO : delai long (cad.timeout_modele), sortie JSON
    imposee pour les nomenclatures, aucun nouvel essai cache (une erreur remonte)."""
    import requests
    from core.llm import contexte_ollama, couches_gpu, est_cloud, reflexion_ollama
    if not est_cloud(modele):
        liberer_vram(modele)
    meme_modele = modele == str(reglage("ollama.modele", "") or "")     # pas de rechargement
    corps = {
        "model": modele, "stream": False, "think": reglage("cad.reflexion", reflexion_ollama(modele)),
        "messages": [{"role": "system", "content": systeme}] + [
            {"role": m["role"], "content": str(m["content"])} for m in historique],
        "options": {"temperature": 0.2, "num_ctx": contexte_ollama() if meme_modele else 8192,
                    **(couches_gpu() if meme_modele else {})},
        "keep_alive": str(reglage("cad.garder_modele", "5m") or "5m"),
    }
    if json_seul:
        corps["format"] = "json"
    delai = max(20, min(int(reglage("cad.timeout_modele", 300) or 300), 900))
    for essai in (1, 2):                  # une erreur 500 d'Ollama est souvent passagere
        try:
            r = requests.post(f"{_hote_ollama()}/api/chat", json=corps, timeout=delai)
        except requests.Timeout:
            raise RuntimeError(f"le modele {modele} n'a pas repondu en {delai} s") from None
        if r.status_code < 500:
            break
        LOG.warning("cad: Ollama erreur %s (essai %s/2) : %s", r.status_code, essai, r.text[:200])
    if r.status_code >= 400:
        raise RuntimeError(f"Ollama a renvoye l'erreur {r.status_code} : {r.text[:300]}")
    return ((r.json().get("message") or {}).get("content") or "").strip()



def est_roulement(description: str) -> bool:
    """Verifie si la description vise un roulement mecanique."""
    texte = sans_accents(str(description or "").lower())
    return "roulement" in texte or "bearing" in texte


def generer_script_roulement(description: str) -> str:
    """Genere le script CadQuery exact pour un roulement ISO (billes, rouleaux ou coniques)."""
    desc = sans_accents(str(description or "").lower())
    m_dim = re.search(r"(\d+(?:[.,]\d+)?)\s*[xX*]\s*(\d+(?:[.,]\d+)?)(?:\s*[xX*]\s*(\d+(?:[.,]\d+)?))?", desc)
    if m_dim:
        d = float(m_dim.group(1).replace(",", "."))
        D = float(m_dim.group(2).replace(",", "."))
        B = float(m_dim.group(3).replace(",", ".")) if m_dim.group(3) else (D - d) * 0.55
    else:
        m_d = re.search(r"(?:diametre|alesage|d[\s=:])\s*(\d+(?:[.,]\d+)?)", desc)
        d = float(m_d.group(1).replace(",", ".")) if m_d else 25.0
        D = d * 2.1
        B = (D - d) * 0.55

    conique = any(k in desc for k in ("conique", "cone", "taper"))
    rouleaux = conique or any(k in desc for k in ("rouleau", "rouleaux", "cylindrique", "aiguille"))

    if conique:
        nb_rouleaux = max(10, min(20, int(d * 0.55)))
        return f"""import cadquery as cq
import math

# Roulement a rouleaux coniques ISO
d = {d:.2f}    # Alesage interieur (mm)
D = {D:.2f}    # Diametre exterieur (mm)
B = {B:.2f}    # Largeur totale (mm)
nb_rouleaux = {nb_rouleaux}
alpha_deg = 14.0

r_int = d / 2.0
r_ext = D / 2.0
r_moyen = (r_int + r_ext) / 2.0
section = r_ext - r_int
d_r_bas = section * 0.28
d_r_haut = d_r_bas * 0.82
h_rouleau = B * 0.72

# 1. Bague interieure (Cone)
r_piste_int = r_moyen - d_r_bas * 0.48
bague_int = cq.Workplane('XY').circle(r_piste_int).circle(r_int).extrude(B)

# 2. Bague exterieure (Cuvette)
r_piste_ext = r_moyen + d_r_bas * 0.48
bague_ext = cq.Workplane('XY').circle(r_ext).circle(r_piste_ext).extrude(B)

# 3. Rouleaux coniques disposes sur le cercle primitif
z_r = (B - h_rouleau) / 2.0
rouleaux = []
for i in range(nb_rouleaux):
    ang = 2.0 * math.pi * i / nb_rouleaux
    x = r_moyen * math.cos(ang)
    y = r_moyen * math.sin(ang)
    cone = cq.Solid.makeCone(d_r_bas / 2.0, d_r_haut / 2.0, h_rouleau)
    rl = (
        cq.Workplane('XY')
        .add(cone)
        .rotate((0, 0, 0), (-math.sin(ang), math.cos(ang), 0), alpha_deg * 0.5)
        .translate((x, y, z_r))
    )
    rouleaux.append(rl)

result = bague_int.union(bague_ext)
for rl in rouleaux:
    result = result.union(rl)
"""
    elif rouleaux:
        nb_rouleaux = max(10, min(24, int(d * 0.55)))
        return f"""import cadquery as cq
import math

# Roulement a rouleaux cylindriques ISO
d = {d:.2f}    # Alesage interieur (mm)
D = {D:.2f}    # Diametre exterieur (mm)
B = {B:.2f}    # Largeur totale (mm)
nb_rouleaux = {nb_rouleaux}

r_int = d / 2.0
r_ext = D / 2.0
r_moyen = (r_int + r_ext) / 2.0
section = r_ext - r_int
d_rouleau = section * 0.26
h_rouleau = B * 0.75

r_piste_int = r_moyen - d_rouleau * 0.5
bague_int = cq.Workplane('XY').circle(r_piste_int).circle(r_int).extrude(B)

r_piste_ext = r_moyen + d_rouleau * 0.5
bague_ext = cq.Workplane('XY').circle(r_ext).circle(r_piste_ext).extrude(B)

z_r = (B - h_rouleau) / 2.0
rouleaux = []
for i in range(nb_rouleaux):
    ang = 2.0 * math.pi * i / nb_rouleaux
    x = r_moyen * math.cos(ang)
    y = r_moyen * math.sin(ang)
    rl = cq.Workplane('XY').workplane(offset=z_r).center(x, y).circle(d_rouleau / 2.0).extrude(h_rouleau)
    rouleaux.append(rl)

result = bague_int.union(bague_ext)
for rl in rouleaux:
    result = result.union(rl)
"""
    else:
        nb_billes = max(7, min(16, int(d * 0.35)))
        return f"""import cadquery as cq
import math

# Roulement a billes ISO
d = {d:.2f}    # Alesage interieur (mm)
D = {D:.2f}    # Diametre exterieur (mm)
B = {B:.2f}    # Largeur totale (mm)
nb_billes = {nb_billes}

r_int = d / 2.0
r_ext = D / 2.0
r_moyen = (r_int + r_ext) / 2.0
section = r_ext - r_int
d_bille = section * 0.32
r_bille = d_bille / 2.0

r_piste_int = r_moyen - r_bille * 0.8
bague_int = cq.Workplane('XY').circle(r_piste_int).circle(r_int).extrude(B)

r_piste_ext = r_moyen + r_bille * 0.8
bague_ext = cq.Workplane('XY').circle(r_ext).circle(r_piste_ext).extrude(B)

z_b = B / 2.0
billes = []
for i in range(nb_billes):
    ang = 2.0 * math.pi * i / nb_billes
    x = r_moyen * math.cos(ang)
    y = r_moyen * math.sin(ang)
    bille = cq.Workplane('XY').workplane(offset=z_b).center(x, y).sphere(r_bille)
    billes.append(bille)

result = bague_int.union(bague_ext)
for b in billes:
    result = result.union(b)
"""


def est_microcontrolleur(description: str) -> bool:
    """Verifie si la description vise un microcontroleur ou circuit integre."""
    texte = sans_accents(str(description or "").lower())
    return any(k in texte for k in (
        "microcontrolleur", "microcontroleur", "microcontroller",
        "circuit integre", "stm32", "atmega", "esp32", "arduino", "puce", "chipset"
    ))


def generer_script_microcontrolleur(description: str) -> str:
    """Genere le script CadQuery exact pour un microcontroleur QFP / DIP realiste."""
    desc = sans_accents(str(description or "").lower())
    is_dip = "dip" in desc
    if is_dip:
        L, W, H = 32.0, 10.0, 3.8
        nb_pins_cote = 14
        pitch = 2.54
    else:
        L, W, H = 14.0, 14.0, 1.4
        nb_pins_cote = 11
        pitch = 1.0

    return f"""import cadquery as cq
import math

# Microcontroleur / Boitier electronique realiste
L = {L:.2f}
W = {W:.2f}
H = {H:.2f}

corps = cq.Workplane('XY').box(L, W, H).edges('|Z').chamfer(0.3)
dot = (
    cq.Workplane('XY')
    .workplane(offset=H / 2.0)
    .center(-L / 2.0 + 1.8, W / 2.0 - 1.8)
    .circle(0.6)
    .cutBlind(-0.2)
)
corps = corps.cut(dot)

pins = []
pin_w = {0.35 if not is_dip else 0.5}
pin_h = {0.2 if not is_dip else 0.3}
pin_ext = {1.2 if not is_dip else 2.5}
nb_pins = {nb_pins_cote}
span_x = (nb_pins - 1) * {pitch}
start_x = -span_x / 2.0

for i in range(nb_pins):
    px = start_x + i * {pitch}
    p_nord = cq.Workplane('XY').center(px, W / 2.0 + pin_ext / 2.0).box(pin_w, pin_ext, pin_h)
    pins.append(p_nord)
    p_sud = cq.Workplane('XY').center(px, -W / 2.0 - pin_ext / 2.0).box(pin_w, pin_ext, pin_h)
    pins.append(p_sud)

if not {is_dip}:
    span_y = (nb_pins - 1) * {pitch}
    start_y = -span_y / 2.0
    for i in range(nb_pins):
        py = start_y + i * {pitch}
        p_est = cq.Workplane('XY').center(L / 2.0 + pin_ext / 2.0, py).box(pin_ext, pin_w, pin_h)
        pins.append(p_est)
        p_ouest = cq.Workplane('XY').center(-L / 2.0 - pin_ext / 2.0, py).box(pin_ext, pin_w, pin_h)
        pins.append(p_ouest)

result = corps
for p in pins:
    result = result.union(p)
"""

def _demander_texte(systeme, historique, assemblage=False):
    from core import llm
    texte_demande = " ".join(str(m.get("content", "")) for m in historique if m.get("role") == "user").lower()
    # Détection élargie de tout composant technique ou mécanique
    est_technique = any(k in texte_demande for k in (
        "roulement", "engrenage", "reducteur", "moteur", "turbine", "pompe", "helice",
        "mecanisme", "complexe", "puissant", "cloud", "chassis", "came", "bielle", "poulie",
        "microcontrolleur", "microcontroleur", "electronique", "carte", "pcb", "circuit",
        "chip", "processeur", "connecteur", "capteur"
    ))

    # 1. Utilisation directe si la session cloud est déjà autorisée
    utiliser_cloud = False
    if getattr(llm, "_CLOUD_AUTORISE_SESSION", False):
        utiliser_cloud = True
    elif est_technique:
        # Demande d'escalade cloud pour composant technique
        if llm.demander_confirmation_cloud("conception CAO précise par modèle puissant"):
            utiliser_cloud = True

    if utiliser_cloud:
        try:
            LOG.info("cad: génération CAO par modèle cloud puissant...")
            fournisseur = llm.fournisseur_cloud()
            reponse = fournisseur.repondre(systeme, historique, [])
            texte = " ".join(getattr(b, "text", "") or "" for b in reponse.content
                             if getattr(b, "type", None) == "text")
            if texte.strip():
                return texte.strip()
        except Exception as e:
            LOG.warning("cad: échec du modèle cloud (%s), repli sur local", e)

    # 2. Modèle local Ollama avec détection de panne/timeout
    modele = _modele_local(assemblage)
    if modele:
        try:
            return _demander_ollama(modele, systeme, historique, json_seul=assemblage)
        except Exception as err_local:
            LOG.warning("cad: modèle local en échec ou trop lent (%s). Basculement vers le cloud...", err_local)
            # Basculement d'urgence vers le cloud si le modèle local ne répond pas ou échoue !
            if llm.demander_confirmation_cloud("le modèle local a échoué ou dépassé le délai"):
                try:
                    LOG.info("cad: basculement cloud accordé après échec local")
                    fournisseur = llm.fournisseur_cloud()
                    reponse = fournisseur.repondre(systeme, historique, [])
                    texte = " ".join(getattr(b, "text", "") or "" for b in reponse.content
                                     if getattr(b, "type", None) == "text")
                    if texte.strip():
                        return texte.strip()
                except Exception as err_cloud:
                    LOG.exception("cad: échec du modèle cloud également: %s", err_cloud)
            raise

    # 3. Repli direct
    reponse = llm.llm().repondre(systeme, historique, [])
    return " ".join(getattr(b, "text", "") or "" for b in reponse.content
                    if getattr(b, "type", None) == "text")


def _demander_code(historique):
    return extraire_code(_demander_texte(SYSTEME_CAD, historique))


def boucle_assemblage(demande, notifier=None):
    """Maquette a plusieurs composants : le modele donne une nomenclature JSON, Jarvis
    construit la geometrie. Renvoie (ok, code, travail, erreur, nomenclature)."""
    from core import cad_assemblage
    travail = _dossier_sortie() / ".travail" / uuid.uuid4().hex[:12]
    historique = [{"role": "user", "content": demande}]
    # Les consignes de l'utilisateur : sa demande, ou seulement sa modification.
    consignes = demande.split("Modification demandee :", 1)[-1]
    reponse, erreur, nomenclature, code = "", "", None, ""
    total = _tentatives()
    for essai in range(1, total + 1):
        if notifier:
            notifier(essai, total)
        try:
            reponse = _demander_texte(cad_assemblage.SYSTEME_ASSEMBLAGE, historique, assemblage=True)
        except Exception as e:
            LOG.exception("cad: appel du modele (assemblage)")
            return False, code, travail, f"Le modele de langage ne repond pas ({e}).", None
        try:
            nomenclature = cad_assemblage.valider(cad_assemblage.extraire_json(reponse))
            # Les cotes dictees (diametre, pas...) priment sur ce que le modele a renvoye.
            nomenclature, imposees = cad_assemblage.imposer_caracteristiques(nomenclature, consignes)
            nomenclature, corrigees = cad_assemblage.corriger_formes(nomenclature)
            imposees += corrigees
            # Les petits modeles empilent souvent des composants au meme point : on les
            # repartit sur leur support avant de construire (deplacements signales).
            nomenclature, ajustements = cad_assemblage.placer(nomenclature)
            nomenclature, vissages = cad_assemblage.visser(nomenclature)
            defauts = cad_assemblage.controler(nomenclature)
            if defauts and essai < total:
                raise ValueError("Montage incorrect :\n- " + "\n- ".join(defauts))
            ajustements = imposees + ajustements + vissages + defauts
            code = cad_assemblage.generer_script(nomenclature, ajustements)
            ok, erreur = executer_dans_docker(travail, code, "apercu")
        except ValueError as e:
            ok, erreur = False, str(e)
        if ok:
            LOG.info("cad: maquette de %d composants (essai %s/%s)",
                     len(nomenclature["pieces"]), essai, total)
            return True, code, travail, "", nomenclature
        LOG.info("cad: maquette essai %s/%s en echec : %s", essai, total,
                 (erreur.splitlines() or [""])[-1])
        historique += [
            {"role": "assistant", "content": reponse},
            {"role": "user", "content": "Cette nomenclature est refusee. Erreur :\n" + erreur +
             "\nRenvoie la nomenclature complete corrigee, uniquement le bloc ```json```."},
        ]
    return False, code, travail, erreur, None


def _noter_conformite(travail, demande):
    """Mesure la piece contre la demande (core/cad_conformite.py) et note le verdict dans
    infos.json. Renvoie les ecarts ; [] si rien n'est mesurable."""
    from core import cad_conformite
    chemin = Path(travail) / "infos.json"
    try:
        infos = json.loads(chemin.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    consignes = demande.split("Modification demandee :", 1)[-1]
    ecarts = cad_conformite.ecarts(consignes, infos)
    infos.update(ecarts=ecarts, conforme=cad_conformite.verifiable(consignes) and not ecarts)
    chemin.write_text(json.dumps(infos, ensure_ascii=False), encoding="utf-8")
    return ecarts


def boucle_generation(demande, notifier=None):
    """Ecris -> lance -> repare. Renvoie (ok, code, travail, message).

    `demande` est le premier message utilisateur (description, ou script courant +
    modification). Chaque echec est renvoye au modele avec l'erreur exacte."""
    travail = _dossier_sortie() / ".travail" / uuid.uuid4().hex[:12]
    historique = [{"role": "user", "content": demande}]
    code, erreur, precedente = "", "", ""
    total = _tentatives()
    for essai in range(1, total + 1):
        if notifier:
            notifier(essai, total)
        try:
            if est_roulement(demande) and essai == 1:
                code = generer_script_roulement(demande)
            elif est_microcontrolleur(demande) and essai == 1:
                code = generer_script_microcontrolleur(demande)
            else:
                code = _demander_code(historique)
        except Exception as e:
            LOG.exception("cad: appel du modele")
            return False, code, travail, f"Le modele de langage ne repond pas ({e})."
        try:
            verifier_code(code)
            ok, erreur = executer_dans_docker(travail, code, "apercu")
        except ValueError as e:
            ok, erreur = False, str(e)
        if ok:
            ecarts = _noter_conformite(travail, demande)
            if not ecarts or essai == total:
                LOG.info("cad: piece generee (essai %s/%s, %d ecart(s))", essai, total, len(ecarts))
                return True, code, travail, ""
            ok, erreur = False, ("La piece est valide mais NON CONFORME a la demande :\n- "
                                 + "\n- ".join(ecarts))
        LOG.info("cad: essai %s/%s en echec : %s", essai, total, erreur.splitlines()[-1:] or "")
        derniere = (erreur.splitlines() or [""])[-1]
        consigne = "Ce script a echoue. Erreur :\n" + erreur
        indice = conseil(erreur)
        if indice:
            consigne += "\nConseil : " + indice
        if derniere and derniere == precedente:
            consigne += ("\nC'est la meme erreur qu'au dernier essai : change d'approche, "
                         "ecris une version plus simple.")
        precedente = derniere
        historique += [
            {"role": "assistant", "content": f"```python\n{code}```"},
            {"role": "user", "content": consigne +
             "\nRenvoie le script complet corrige, uniquement le bloc ```python```."},
        ]
    return False, code, travail, erreur


# ------------------------------------------------------------------ apercu (fenetre)

def url_apercu():
    try:
        import hud
        return f"http://127.0.0.1:{hud.PORT}/cad"
    except Exception:
        return "http://127.0.0.1:8770/cad"


def ouvrir_fenetre_apercu():
    """Ouvre la page d'apercu (fenetre Brave dediee, sinon navigateur). Demarre le
    serveur du HUD s'il ne tourne pas encore (usage hors Jarvis)."""
    try:
        import subprocess as sp
        import webbrowser
        import hud
        if hud._SERVEUR is None:
            hud.demarrer(ouvrir=False)
        if hud.afficher_dans_hud("cao"):        # fenetre holographique du HUD Stark
            return
        exe = hud._navigateur_application()
        if exe:
            sp.Popen([exe, f"--app={url_apercu()}", "--window-size=1280,860"], close_fds=True)
        else:
            webbrowser.open(url_apercu())
    except Exception:
        LOG.exception("cad: ouverture de l'apercu")


# ------------------------------------------------------------------ taches

def _parler(texte):
    try:
        from core import voix
        voix.parler(texte)
    except Exception:
        LOG.info("(annonce CAO non vocalisee) %s", texte)


def _generer(demande, description, mode="piece", precedent=None):
    """Corps de la tache de fond (generation ou modification). `precedent` : l'etat de
    l'apercu avant une modification, restaure si elle echoue."""
    def notifier(essai, total):
        premier = ("Le modele etablit la nomenclature des composants..." if mode == "assemblage"
                   else "Ecriture du script CadQuery...")
        _maj(tentative=essai, tentatives=total,
             message=premier if essai == 1 else f"Correction automatique ({essai}/{total})...")

    nomenclature = None
    if mode == "assemblage":
        ok, code, travail, erreur, nomenclature = boucle_assemblage(demande, notifier)
    elif mode == "roulement":
        travail = _dossier_sortie() / ".travail" / uuid.uuid4().hex[:12]
        code = generer_script_roulement(description)
        try:
            verifier_code(code)
            ok, erreur = executer_dans_docker(travail, code, "apercu")
        except ValueError as e:
            ok, erreur = False, str(e)
    elif mode == "microcontrolleur":
        travail = _dossier_sortie() / ".travail" / uuid.uuid4().hex[:12]
        code = generer_script_microcontrolleur(description)
        try:
            verifier_code(code)
            ok, erreur = executer_dans_docker(travail, code, "apercu")
        except ValueError as e:
            ok, erreur = False, str(e)
    else:
        ok, code, travail, erreur = boucle_generation(demande, notifier)
    if not ok and precedent:
        derniere = erreur.splitlines()[-1] if erreur else "erreur inconnue"
        _maj(statut="pret", description=precedent["description"], mode=precedent["mode"],
             attente_validation=time.time(),
             message=f"Modification impossible ({derniere[:120]}) : l'apercu precedent reste affiche.")
        _parler("Je n'ai pas reussi cette modification ; l'apercu precedent est toujours la. "
                "Reformule la modification, ou dis-moi si tu le valides tel quel.")
        return
    if not ok:
        essais = _ETAT["tentative"] or 1
        _maj(statut="erreur", message=f"Echec apres {essais} essai{'s' if essais > 1 else ''} : "
             + (erreur.splitlines()[-1] if erreur else "erreur inconnue"))
        if "ne repond pas" in (erreur or ""):
            _parler("Le modele de conception ne repond pas : " + erreur.split("(", 1)[-1].rstrip(").")
                    + ". Verifie qu'Ollama tourne, puis redemande.")
        else:
            _parler("Je n'ai pas reussi a modeliser ça. "
                    "Reformule plus simplement ou donne les caracteristiques principales.")
        return
    infos = None
    try:
        infos = json.loads((Path(travail) / "infos.json").read_text(encoding="utf-8"))
    except Exception:
        pass
    ancien = _SCRIPT["travail"]
    _SCRIPT.update(code=code, travail=travail, nomenclature=nomenclature)
    if ancien and Path(ancien) != Path(travail):
        shutil.rmtree(ancien, ignore_errors=True)
    nb = len((infos or {}).get("pieces") or [])
    if infos is not None:
        from core import cad_assemblage
        infos["conceptuelle"] = mode == "assemblage" and cad_assemblage.est_conceptuelle(nomenclature)
    with _VERROU:
        _ETAT.update(statut="pret", description=description, infos=infos, fichiers=[], mode=mode,
                     attente_validation=time.time(),
                     message="Apercu seulement : aucun fichier STEP n'est cree tant que tu ne "
                             "valides pas. Modifie, eclate la vue, puis valide.")
        _ETAT["version"] += 1
        _ETAT["vue"] = {"eclate": 0.0, "axe": "tout", "version": _ETAT["vue"]["version"] + 1}
    dims = (infos or {}).get("dimensions")
    cotes = (f" Encombrement {dims[0]:g} par {dims[1]:g} par {dims[2]:g} millimetres."
             if dims else "")
    quoi = (f"La maquette 3D est affichee : {nb} composants." if nb > 1
            else "L'apercu 3D est affiche.")
    if (infos or {}).get("ecarts"):
        cotes += " Attention, non conforme a ta demande : " + " ; ".join(infos["ecarts"]) + "."
    elif (infos or {}).get("conforme"):
        cotes += " Cotes verifiees sur le solide : conformes a ta demande."
    _parler(quoi + cotes + " Tu peux me demander une modification ou d'eclater la vue. "
            "Tu valides pour que je cree le fichier STEP ?")


def _purger_travail():
    """Supprime les dossiers de travail sauf celui de l'apercu affiche (essais rates,
    sessions precedentes). Les exports de output/cad ne sont jamais touches."""
    racine = _dossier_sortie() / ".travail"
    garde = Path(_SCRIPT["travail"]).resolve() if _SCRIPT["travail"] else None
    if not racine.is_dir():
        return
    for dossier in racine.iterdir():
        if dossier.is_dir() and dossier.resolve() != garde:
            shutil.rmtree(dossier, ignore_errors=True)


def _lancer(demande, description, mode="piece", modification=False):
    """Lance la generation en fond. Renvoie un message, ou None si deja occupe."""
    with _VERROU:
        fil = _TACHE["fil"]
        if fil is not None and fil.is_alive():
            return None
        precedent = ({"description": _ETAT["description"], "mode": _ETAT["mode"]}
                     if modification and _SCRIPT["code"] and _ETAT["statut"] in ("pret", "exporte")
                     else None)
    _purger_travail()
    with _VERROU:
        _ETAT.update(statut="generation", description=description, message="Preparation...",
                     tentative=0, tentatives=_tentatives(), fichiers=[], mode=mode,
                     attente_validation=0.0)
    fil = threading.Thread(target=_generer, args=(demande, description, mode, precedent),
                           name="cad-generation", daemon=True)
    _TACHE["fil"] = fil
    fil.start()
    ouvrir_fenetre_apercu()
    return fil


def _nom_fichier(description):
    mots = re.sub(r"[^a-z0-9]+", "-", sans_accents(description.lower())).strip("-")
    mots = "-".join(mots.split("-")[:6]) or "piece"
    return f"{mots}-{datetime.now():%Y%m%d-%H%M%S}"


def _mise_en_plan(travail, cible):
    """Plan cote PDF (core/cad_plan.py). Un plan rate ne fait jamais perdre le STEP."""
    from core import cad_plan
    try:
        ok, erreur = executer_dans_docker(travail, _SCRIPT["code"], "plan", delai=max(_timeout(), 180))
        if not ok:
            LOG.warning("cad: plan cote impossible : %s", erreur[-200:])
            return None
        donnees = json.loads((Path(travail) / "plan.json").read_text(encoding="utf-8"))
        nomenclature = _SCRIPT.get("nomenclature") or {}
        titre = nomenclature.get("nom") or _ETAT["description"]
        return Path(cad_plan.ecrire_pdf(donnees, cible, titre, nomenclature.get("pieces")))
    except Exception:
        LOG.exception("cad: plan cote")
        return None


def valider():
    """Exporte la piece courante (STEP, + formats configures) dans output/cad/.
    Renvoie (ok, message)."""
    with _VERROU:
        statut = _ETAT["statut"]
    if statut == "generation":
        return False, "La piece est encore en cours de generation."
    if _ETAT.get("mode") == "import":
        return False, (f"Ce modele vient d'un fichier telecharge ({_ETAT['source']}) : il n'y a "
                       "rien a exporter, l'original est dans tes Telechargements.")
    if statut not in ("pret", "exporte") or not _SCRIPT["code"]:
        return False, "Aucun apercu a valider. Decris d'abord une piece."
    formats = _formats()
    _maj(statut="export", message="Export " + ", ".join(f.upper() for f in formats) + "...")
    travail = Path(_SCRIPT["travail"])
    ok, erreur = executer_dans_docker(travail, _SCRIPT["code"], "export", formats)
    if not ok:
        _maj(statut="pret", message="Export impossible : " + erreur.splitlines()[-1])
        return False, "L'export a echoue : " + erreur.splitlines()[-1]
    sortie = _dossier_sortie()
    sortie.mkdir(parents=True, exist_ok=True)
    base = _nom_fichier((_SCRIPT.get("nomenclature") or {}).get("nom") or _ETAT["description"])
    fichiers = []
    for fmt in formats:
        cible = sortie / f"{base}.{fmt}"
        shutil.copyfile(travail / f"piece.{fmt}", cible)
        fichiers.append(cible)
    script = sortie / f"{base}.py"                     # le script, pour le retravailler
    script.write_text(_SCRIPT["code"], encoding="utf-8")
    if _SCRIPT.get("nomenclature"):                   # la liste des composants, lisible
        (sortie / f"{base}.nomenclature.json").write_text(
            json.dumps(_SCRIPT["nomenclature"], ensure_ascii=False, indent=2), encoding="utf-8")
    plan = _mise_en_plan(travail, sortie / f"{base}.pdf")
    if plan:
        fichiers.append(plan)
    relatifs = [str(f.relative_to(RACINE)) if f.is_relative_to(RACINE) else str(f)
                for f in fichiers]
    _maj(statut="exporte", fichiers=relatifs, attente_validation=0.0,
         message="Exporte : " + ", ".join(relatifs))
    LOG.info("cad: export %s", relatifs)
    return True, "C'est exporte : " + ", ".join(Path(f).name for f in relatifs) + \
        f", dans le dossier {Path(relatifs[0]).parent}."


# ------------------------------------------------------------------ outils vocaux

def _indisponible():
    ok, raison = docker_pret()
    return None if ok else raison + " La CAO a besoin de Docker pour executer les scripts."


@outil(
    nom="concevoir_piece",
    description="Point d'entree de TOUTE demande de conception 3D : 'concois / modelise / "
                "cree / dessine ...'. A appeler DIRECTEMENT, sans question ni explication. "
                "Il decide seul : piece simple (vis, ecrou, support, equerre, plaque...) -> "
                "Jarvis la modelise et ouvre l'apercu ; objet complexe (moteur, mecanisme, "
                "robot, helicoptere...) -> il ouvre la recherche GrabCAD dans le navigateur ; "
                "doute -> il pose la question. Transmets la demande complete avec ses cotes.",
    parametres={
        "type": "object",
        "properties": {
            "description": {"type": "string",
                            "description": "Demande complete (objet, caracteristiques, cotes en mm)."},
            "type": {"type": "string", "enum": ["auto", "simple", "complexe"],
                     "description": "auto (defaut) ; simple ou complexe seulement si "
                                    "l'utilisateur l'a precise."},
        },
        "required": ["description"],
    },
    final=True,
)
def concevoir_piece(description: str = "", type: str = "auto", **autres) -> str:
    from core import cad_assemblage, cad_bibliotheque
    # Un petit modele se trompe parfois de nom d'argument (« piece=... ») : on recupere
    # le texte au lieu de planter.
    description = str(description or next((v for v in autres.values() if isinstance(v, str)
                                           and v.strip()), "")).strip()
    if not description:
        return "Decris-moi ce que je dois concevoir, avec ses caracteristiques."
    genre = type if type in ("simple", "complexe") else cad_bibliotheque.classer(description)
    LOG.info("cad: demande classee %s : %s", genre, description[:80])
    if genre == "doute":
        _DOUTE.update(description=description, t=time.time())
        return cad_bibliotheque.QUESTION_DOUTE
    _DOUTE.update(description="", t=0.0)
    if genre == "complexe":
        return chercher_modele_3d(description, objet_complexe=True)
    raison = _indisponible()
    if raison:
        return raison
    # Piece simple : la visserie passe par les formes ISO de Jarvis (filetage reel),
    # le reste par un script CadQuery ecrit par le modele.
    if cad_assemblage.est_visserie(description):
        lance = _lancer(f"Objet a concevoir : {description}", description, "assemblage")
    elif est_roulement(description):
        lance = _lancer(f"Piece a modeliser : {description}", description, "roulement")
    elif est_microcontrolleur(description):
        lance = _lancer(f"Piece a modeliser : {description}", description, "microcontrolleur")
    else:
        lance = _lancer(f"Piece a modeliser : {description}", description, "piece")
    message = ("L'apercu 3D s'ouvre ; je te previens quand il est pret. Aucun fichier n'est "
               "cree avant ta validation.")
    if lance is None:
        return "Une conception est deja en cours, attends qu'elle soit prete."
    return message


@outil(
    nom="chercher_modele_3d",
    description="Ouvre la bibliotheque GrabCAD dans le navigateur sur la recherche d'un "
                "modele 3D existant (objet complexe : moteur, mecanisme, robot...), avec des "
                "termes anglais. Pour 'cherche un modele de moteur sur GrabCAD', 'trouve-moi "
                "un modele 3D de reducteur'.",
    parametres={
        "type": "object",
        "properties": {
            "recherche": {"type": "string", "description": "L'objet cherche, en francais ou en anglais."},
        },
        "required": ["recherche"],
    },
    final=True,
)
def chercher_modele_3d(recherche: str, objet_complexe: bool = False) -> str:
    from core import cad_bibliotheque, ouvrir_web
    termes = cad_bibliotheque.termes_recherche(recherche)
    if not termes:
        return "Dis-moi quel objet chercher dans la bibliotheque."
    url = cad_bibliotheque.url_grabcad(termes)
    if not ouvrir_web.ouvrir_url(url):
        return f"Je n'ai pas pu ouvrir le navigateur. La recherche est : {url}"
    LOG.info("cad: recherche GrabCAD %s", url)
    navigateur = ouvrir_web.nom_navigateur()
    debut = ("C'est un objet complexe : je ne le modelise pas moi-meme. " if objet_complexe else "")
    return (f"{debut}J'ai ouvert GrabCAD dans {navigateur} sur « {termes} ». Choisis un "
            "modele, telecharge-le en STEP (ou STL), puis dis-moi « affiche le fichier "
            "telecharge ».")


@outil(
    nom="afficher_fichier_3d",
    description="Affiche N'IMPORTE QUEL fichier 3D de l'ordinateur dans l'apercu 3D du HUD "
                "(rotation, zoom, vue eclatee si c'est un assemblage) : STEP/STP, IGES, BREP, "
                "STL, OBJ, PLY, OFF, ou zip qui en contient. Pour 'affiche le fichier que j'ai "
                "telecharge', 'montre le moteur de mes telechargements', 'ouvre "
                "C:\\...\\piece.step'.",
    parametres={
        "type": "object",
        "properties": {
            "fichier": {"type": "string",
                        "description": "Chemin complet du fichier ou du dossier, OU mots du nom "
                                       "du fichier (cherche dans Telechargements), OU vide pour "
                                       "le plus recent."},
        },
    },
    final=True,
)
def afficher_fichier_3d(fichier: str = "", **autres) -> str:
    from core import cad_bibliotheque
    fichier = str(fichier or autres.get("nom") or autres.get("chemin") or "").strip()
    cible = cad_bibliotheque.chemin_dans_texte(fichier) or (
        Path(fichier.strip('"')) if fichier and Path(fichier.strip('"')).is_file() else None)
    if cible is not None and cible.is_dir():             # un dossier : son meilleur fichier 3D
        dossier, cible = cible, cad_bibliotheque.trouver_telechargement("", dossier=cible)
        if cible is None:
            return f"Je ne trouve aucun fichier 3D dans {dossier}."
    if cible is None:
        dossier = cad_bibliotheque.dossier_telechargements()
        cible = cad_bibliotheque.trouver_telechargement(fichier, dossier=dossier)
        if cible is None:
            return (f"Je ne trouve aucun fichier 3D dans {dossier}. Donne-moi le chemin complet "
                    "du fichier.")
    explication = cad_bibliotheque.explication_format(cible)
    if explication:
        return explication
    if cible.suffix.lower() in cad_bibliotheque.FORMATS_CAO:   # un zip est verifie a l'extraction
        raison = _indisponible()
        if raison:
            return raison
    with _VERROU:
        occupe = _TACHE["fil"] is not None and _TACHE["fil"].is_alive()
    if occupe:
        return "Une conception ou un chargement est deja en cours, attends qu'il soit pret."
    _purger_travail()
    with _VERROU:
        _ETAT.update(statut="generation", description=cible.name, mode="import",
                     message=f"Chargement de {cible.name}...", tentative=1, tentatives=1,
                     fichiers=[], attente_validation=0.0, source=cible.name)
    fil = threading.Thread(target=_importer, args=(cible,), name="cad-import", daemon=True)
    _TACHE["fil"] = fil
    fil.start()
    ouvrir_fenetre_apercu()
    conversion = (" Je le convertis en maillage, ça peut prendre une minute."
                  if cible.suffix.lower() in cad_bibliotheque.FORMATS_CAO or cible.suffix.lower() == ".zip"
                  else "")
    return f"J'ouvre {cible.name} dans l'apercu 3D.{conversion} Je te previens quand il est affiche."


def _importer(fichier):
    """Tache de fond : modele telecharge -> apercu (STEP via le conteneur, STL direct)."""
    from core import cad_bibliotheque
    travail = _dossier_sortie() / ".travail" / uuid.uuid4().hex[:12]
    try:
        source, nom_source = cad_bibliotheque.extraire_modele(fichier, travail)
        if source.suffix in (".step", ".iges", ".brep"):
            # Format CAO (surfaces exactes) : converti en maillage dans le conteneur
            # (OpenCascade), piece par piece, avec les noms de l'assemblage.
            raison = _indisponible()
            if raison:
                raise ValueError(raison)
            ok, erreur = executer_dans_docker(travail, "", "importer",
                                              delai=int(reglage("cad.timeout_import", 300) or 300))
            if not ok:
                raise ValueError((erreur.splitlines() or ["erreur inconnue"])[-1])
            infos = json.loads((travail / "infos.json").read_text(encoding="utf-8"))
        else:
            # Maillage (STL, OBJ, PLY, OFF) : lu ici. Un OBJ garde ses objets comme pieces ;
            # une piece unique est decoupee par la page en parties connexes.
            from core import maillages
            infos = maillages.ecrire_apercu(maillages.lire(source), travail)
    except Exception as e:
        LOG.exception("cad: import de %s", fichier)
        shutil.rmtree(travail, ignore_errors=True)
        _maj(statut="erreur", message=f"Import impossible : {str(e)[:200]}")
        _parler(f"Je n'ai pas pu afficher {fichier.name} : {str(e)[:160]}")
        return
    infos["conceptuelle"] = False
    infos["source"] = nom_source
    ancien = _SCRIPT["travail"]
    _SCRIPT.update(code="", travail=travail, nomenclature=None)
    if ancien and Path(ancien) != Path(travail):
        shutil.rmtree(ancien, ignore_errors=True)
    nb = len(infos.get("pieces") or [])
    with _VERROU:
        _ETAT.update(statut="pret", infos=infos, mode="import", attente_validation=0.0,
                     message=f"Modele telecharge : {nom_source}. Vue eclatee : curseur ou "
                             "« eclate la vue sur l'axe Z ».")
        _ETAT["version"] += 1
        _ETAT["vue"] = {"eclate": 0.0, "axe": "tout", "version": _ETAT["vue"]["version"] + 1}
    dims = infos.get("dimensions")
    cotes = (f" Encombrement {dims[0]:g} par {dims[1]:g} par {dims[2]:g} millimetres."
             if dims else "")
    if nb > 1:
        suite = f" {nb} pieces.{cotes} Tu peux eclater la vue sur un axe pour voir l'interieur."
    elif infos.get("separer"):
        suite = (f"{cotes} Tourne-le a la souris ; s'il contient plusieurs parties separees, la "
                 "vue eclatee apparait.")
    else:
        suite = f" C'est une piece unique.{cotes} Tourne-la a la souris."
    _parler(f"{nom_source} est affiche.{suite}")


@outil(
    nom="modifier_piece",
    description="Modifie la piece CAO affichee dans l'apercu 3D. A utiliser pour "
                "'rends-la plus epaisse', 'ajoute un trou au centre', 'mets des conges', "
                "'passe la longueur a 80 mm' apres concevoir_piece.",
    parametres={
        "type": "object",
        "properties": {
            "instruction": {"type": "string", "description": "La modification demandee."},
        },
        "required": ["instruction"],
    },
    lent=True,
    phrase_attente="Je modifie la piece.",
    final=True,
)
def modifier_piece(instruction: str) -> str:
    instruction = str(instruction or "").strip()
    if _ETAT.get("mode") == "import":
        return ("Ce modele vient d'un fichier telecharge : je ne peux pas le modifier. "
                "Je peux l'eclater sur un axe, ou concevoir moi-meme une piece simple.")
    if not _SCRIPT["code"]:
        return "Il n'y a pas encore de piece. Decris d'abord celle que tu veux."
    if not instruction:
        return "Dis-moi ce qu'il faut changer sur la piece."
    raison = _indisponible()
    if raison:
        return raison
    description = f"{_ETAT['description']} ; modification : {instruction}"
    if _ETAT.get("mode") == "assemblage" and _SCRIPT.get("nomenclature"):
        from core import cad_assemblage
        demande = (f"Voici la nomenclature actuelle de « {_ETAT['description']} » :\n```json\n"
                   f"{cad_assemblage.texte_pour_modification(_SCRIPT['nomenclature'])}\n```\n"
                   f"Modification demandee : {instruction}\n"
                   "Renvoie la nomenclature complete modifiee.")
        mode = "assemblage"
    else:
        demande = (f"Voici le script CadQuery actuel de la piece « {_ETAT['description']} » :\n"
                   f"```python\n{_SCRIPT['code']}```\n"
                   f"Modification demandee : {instruction}\nRenvoie le script complet modifie.")
        mode = "piece"
    if _lancer(demande, description, mode, modification=True) is None:
        return "Une modelisation est deja en cours, attends qu'elle soit prete."
    return "Je modifie, l'apercu se mettra a jour."


@outil(
    nom="valider_piece",
    description="Valide la piece CAO affichee dans l'apercu et exporte le fichier STEP final "
                "dans output/cad. A utiliser pour 'valide la piece', 'c'est bon, exporte', "
                "'genere le STEP', 'enregistre la piece'.",
    lent=True,
    phrase_attente="J'exporte le fichier STEP.",
    affichage="toujours",
    final=True,
)
def valider_piece() -> str:
    return valider()[1]


@outil(
    nom="refuser_apercu",
    description="L'utilisateur ne valide pas l'apercu CAO affiche (il repond non a « tu "
                "valides ? ») sans dire quoi changer.",
    final=True,
)
def refuser_apercu() -> str:
    _maj(attente_validation=time.time())
    return ("D'accord, je n'exporte rien. Dis-moi ce qu'il faut changer : une cote, un "
            "composant, une forme.")


@outil(
    nom="vue_eclatee",
    description="Eclate (desassemble) la maquette 3D affichee pour voir chaque composant "
                "separement, ou la rassemble. Pour 'eclate la vue', 'desassemble', 'ecarte "
                "les composants sur l'axe Z', 'vue eclatee a fond', 'rassemble'.",
    parametres={
        "type": "object",
        "properties": {
            "axe": {"type": "string", "enum": ["tout", "x", "y", "z"],
                    "description": "Direction de l'eclatement ; tout = dans toutes les directions."},
            "niveau": {"type": "number",
                       "description": "0 = rassemble, 1 = eclatement maximal. 0.6 par defaut."},
        },
    },
    final=True,
)
def vue_eclatee(axe: str = "tout", niveau: float = 0.6) -> str:
    if _ETAT["statut"] in ("vide", "generation"):
        return "Il n'y a pas encore de maquette affichee a eclater."
    axe = str(axe or "tout").lower().strip()
    axe = axe if axe in ("tout", "x", "y", "z") else "tout"
    try:
        niveau = max(0.0, min(float(niveau), 1.0))
    except (TypeError, ValueError):
        niveau = 0.6
    with _VERROU:
        _ETAT["vue"] = {"eclate": niveau, "axe": axe, "version": _ETAT["vue"]["version"] + 1}
    if niveau == 0:
        return "Je rassemble la maquette."
    direction = "dans toutes les directions" if axe == "tout" else "sur l’axe " + axe.upper()
    return f"Vue eclatee {direction}."


ACTIONS_VUE = {
    "tourner_gauche": "Je tourne la pièce vers la gauche.",
    "tourner_droite": "Je tourne la pièce vers la droite.",
    "incliner_haut": "Je l'incline vers le haut.",
    "incliner_bas": "Je l'incline vers le bas.",
    "zoom_avant": "Je zoome.",
    "zoom_arriere": "Je dézoome.",
    "vue_dessus": "Vue de dessus.",
    "vue_face": "Vue de face.",
    "vue_cote": "Vue de côté.",
    "vue_iso": "Vue isométrique.",
    "recentrer": "Je recentre la pièce.",
}


@outil(
    nom="manipuler_vue_cao",
    description="Fait tourner, incliner, zoomer ou recentrer la piece 3D affichee dans la "
                "vue CAO : 'tourne a gauche', 'tourne-la a droite', 'montre le dessus', "
                "'vue de face', 'zoome', 'dezoome', 'recentre'. (Pour eclater : vue_eclatee.)",
    parametres={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": sorted(ACTIONS_VUE)},
        },
        "required": ["action"],
    },
    final=True,
)
def manipuler_vue_cao(action: str = "") -> str:
    if _ETAT["statut"] in ("vide", "generation"):
        return "Il n'y a pas encore de pièce affichée dans la vue CAO."
    action = str(action or "").strip().lower()
    if action not in ACTIONS_VUE:
        return "Je ne connais pas ce mouvement : tourner, incliner, zoomer, vue de dessus ou de face."
    with _VERROU:
        _ETAT["commande"] = {"action": action, "version": _ETAT["commande"]["version"] + 1}
    return ACTIONS_VUE[action]


# ------------------------------------------------------------------ routage direct

_VERBES_CONCEPTION = {
    "cree", "creer", "crees", "concois", "concevoir", "concoit", "modelise", "modeliser",
    "modelises", "dessine", "dessiner", "dessines", "fabrique", "fabriquer", "construis",
    "construire", "genere", "generer", "imagine", "imaginer", "design", "designe",
}
_OBJETS_CONCEPTION = {
    "piece", "pcb", "carte", "circuit", "prothese", "orthese", "exosquelette", "robot",
    "bras", "main", "drone", "boitier", "support", "equerre", "plaque", "entretoise",
    "engrenage", "pignon", "poulie", "axe", "bride", "capot", "coque", "chassis", "cadre",
    "dispositif", "appareil", "systeme", "maquette", "assemblage", "montage", "objet",
    "modele", "boite", "station", "machine", "pince", "roue", "bouchon", "adaptateur",
    "vis", "boulon", "ecrou", "rondelle", "tige", "goujon", "ressort", "rivet", "visserie",
    "helicoptere", "avion", "fusee", "voiture", "vehicule", "moteur", "reducteur", "turbine",
    "helice", "aile", "rotor", "manchon", "palier", "roulement", "arbre", "came", "levier",
    "charniere", "crochet", "poignee", "bague", "joint", "tube", "profile", "prototype",
}
# Verbes qui ne veulent dire que « fais-le en 3D » : n'importe quel objet est accepte.
_VERBES_3D = {"modelise", "modeliser", "modelises", "concois", "concevoir", "concoit"}
_PREFIXES_DEMANDE = ("hey jarvis ", "jarvis ", "est ce que tu peux ", "est ce que tu pourrais ",
                     "peux tu ", "tu peux ", "pourrais tu ", "je veux que tu ",
                     "j aimerais que tu ", "je voudrais que tu ", "fais moi ", "fais ")



def _extraire_description_conception(phrase: str) -> str:
    """Extrait le sujet de la conception 3D en nettoyant la politesse et la formule."""
    texte = str(phrase or "").strip()
    texte = re.sub(r"^\s*(hey\s+)?jarvis[\s,:]*", "", texte, flags=re.I).strip()
    motifs_debut = [
        r"^(?:est[-\s]ce\s+que\s+tu\s+(?:peux|pourrais)|peux[-\s]tu|tu\s+peux|pourrais[-\s]tu|je\s+(?:veux|voudrais|souhaite|aimerais)(?:\s+que\s+tu)?)\s*",
        r"^(?:(?:me|nous)\s+)?(?:faire|creer|concevoir|modeliser|dessiner|generer)\s*",
        r"^(?:fais|fait|cree|lance|demarre|concois|modelise|dessine)(?:[-\s]moi|[-\s]nous)?\s*",
        r"^(?:en\s+(?:3d|trois\s+d|cao)\s+)",
        r"^(?:de\s+la\s+|une\s+|un\s+|la\s+|le\s+)?(?:conception|modelisation|cao|dessin|creation|modele|fichier)\s+(?:3d|en\s+3d|trois\s+d|cao)?\s*(?:d['’]|de\s+l['’]|de\s+la\s+|du\s+|des\s+|de\s+|pour\s+)?",
    ]
    for _ in range(3):
        for motif in motifs_debut:
            texte = re.sub(motif, "", texte, flags=re.I).strip()
    texte = re.sub(r"^(?:d['’]|['’]|de\s+l['’]|de\s+la\s+|du\s+|des\s+|de\s+)", "", texte, flags=re.I).strip()
    texte = re.sub(r"\s+en\s+(?:3d|trois\s+d|cao)\b", "", texte, flags=re.I).strip()
    texte = re.sub(r"\b(un|une|le|la|de|du|des)\s+(?:d['’]\s*)?\1\b", r"\1", texte, flags=re.I).strip()
    texte = texte.strip("'\" \t\r\n")
    return texte or phrase

_MOUVEMENTS_VUE = (
    (r"\b(?:tourne|pivote|fais tourner)\b.*\bgauche\b", "tourner_gauche"),
    (r"\b(?:tourne|pivote|fais tourner)\b.*\bdroite\b", "tourner_droite"),
    (r"\b(?:incline|bascule)\b.*\b(?:haut|arriere)\b", "incliner_haut"),
    (r"\b(?:incline|bascule)\b.*\b(?:bas|avant)\b", "incliner_bas"),
    (r"\b(?:vue|montre|regarde)\b.*\b(?:dessus|haut)\b", "vue_dessus"),
    (r"\b(?:vue|montre|regarde)\b.*\b(?:face|devant)\b", "vue_face"),
    (r"\b(?:vue|montre|regarde)\b.*\b(?:cote|profil)\b", "vue_cote"),
    (r"\bvue (?:iso|isometrique|3 4)\b", "vue_iso"),
    (r"\b(?:dezoome|dezoomer|zoom arriere|recule|eloigne)\b", "zoom_arriere"),
    (r"\b(?:zoome|zoomer|zoom avant|rapproche|agrandis)\b", "zoom_avant"),
    (r"\b(?:recentre|recentrer|cadre la piece)\b", "recentrer"),
)


def action_vue(texte):
    """Mouvement de camera demande dans une phrase normalisee, ou None."""
    for motif, action in _MOUVEMENTS_VUE:
        if re.search(motif, texte):
            return action
    return None


def router_conception(phrase, piece=""):
    """Route sans passer par le modele de conversation (qui tend a « baratiner ») :
    « cree-moi un PCB... » -> concevoir_piece ; « eclate la vue » -> vue_eclatee."""
    if piece:                                    # les satellites n'ont pas d'ecran
        return None
    texte = " ".join(re.sub(r"[^a-z0-9]+", " ", sans_accents(str(phrase or "").lower())).split())
    mots = texte.split()
    if not mots:
        return None
    reponse_doute = _router_doute(mots)
    if reponse_doute:
        return reponse_doute

    # Dialogue apres apercu : eclater la vue, valider, etc.
    if _ETAT["statut"] not in ("vide", "generation"):
        dialogue = _router_dialogue(texte, mots, phrase)
        if dialogue:
            return dialogue
        if any(m in mots for m in ("eclate", "eclater", "desassemble", "desassembler",
                                   "eclatee", "ecarte", "separe")):
            axe = next((a for a in ("x", "y", "z") if f" axe {a}" in f" {texte}"
                        or f" sur {a}" in f" {texte}"), "tout")
            return "vue_eclatee", {"axe": axe, "niveau": 0.6}
        if mots[0] in ("rassemble", "reassemble", "remonte") or "rassemble" in mots:
            return "vue_eclatee", {"axe": "tout", "niveau": 0.0}
        mouvement = action_vue(texte)
        if mouvement:
            return "manipuler_vue_cao", {"action": mouvement}

    # 1. Detection prioritaire d'une intention de conception 3D / CAO
    # (avant la bibliotheque pour eviter que 'fais-moi une conception 3D' ne soit confondu avec 'fais voir un fichier')
    est_conception_3d = (
        "conception 3d" in texte or "conception en 3d" in texte
        or "modelisation 3d" in texte or "modele 3d" in texte
        or "piece 3d" in texte or "objet 3d" in texte
        or "fichier 3d" in texte or "fichier step" in texte or "fichier stl" in texte
        or "cao 3d" in texte or "de la cao" in texte or "en cao" in texte
        or "en 3d" in texte or "en trois d" in texte
        or any(v in mots for v in ("modelise", "modeliser", "modelises", "concois", "concevoir", "concoit"))
    )
    # Ne pas intercepter si l'utilisateur demande explicitement d'afficher ou chercher un fichier
    demande_affichage = any(texte.startswith(v) for v in ("affiche", "montre", "ouvre", "visualise", "charge", "cherche", "trouve"))
    if est_conception_3d and not demande_affichage:
        desc = _extraire_description_conception(phrase)
        if desc:
            return "concevoir_piece", {"description": desc}

    bibliotheque = _router_bibliotheque(texte, mots, phrase)
    if bibliotheque:
        return bibliotheque

    # 2. Conception implicite (verbes de creation + objet mecanique ou complexe)
    fais = False
    prefixes_elargis = _PREFIXES_DEMANDE + (
        "fait moi ", "fait ", "fais nous ", "fait nous ",
        "lance ", "demarre ", "je veux ", "je voudrais "
    )
    for prefixe in prefixes_elargis:
        if texte.startswith(prefixe):
            texte = texte[len(prefixe):]
            fais = fais or prefixe.startswith("fais") or prefixe.startswith("fait")
    mots = texte.split()
    if mots and mots[0] in ("moi", "m", "me"):
        mots = mots[1:]
    en_3d = " en 3d" in f" {texte}" or " en trois d" in f" {texte}"
    if mots and (mots[0] in _VERBES_3D or (mots[0] in _VERBES_CONCEPTION and en_3d)):
        return "concevoir_piece", {"description": _extraire_description_conception(phrase)}
    if mots and mots[0] in _VERBES_CONCEPTION:
        objets = mots[1:]
    elif fais and mots and mots[0] in ("un", "une", "le", "la", "des", "mon", "ma"):
        objets = mots[1:2]                       # l'objet doit suivre directement
    else:
        return None
    from core import cad_bibliotheque
    if not (set(objets) & _OBJETS_CONCEPTION or any(c in texte for c in cad_bibliotheque.COMPLEXES)):
        return None
    return "concevoir_piece", {"description": _extraire_description_conception(phrase)}


_VERBES_AFFICHER = {"affiche", "afficher", "ouvre", "ouvrir", "charge", "charger", "montre",
                    "montrer", "importe", "importer", "visualise", "visualiser", "fais"}
_MOTS_TELECHARGE = {"telecharge", "telecharges", "telechargee", "telechargees",
                    "telechargement", "telechargements", "step", "stp", "stl", "obj", "ply",
                    "off", "iges", "igs", "brep", "grabcad", "3d", "hud", "visualiseur", "cao",
                    "zip"}


def _router_doute(mots):
    """Reponse a « piece simple ou objet complexe ? »."""
    if not (_DOUTE["description"] and time.time() - _DOUTE["t"] < DELAI_DOUTE):
        return None
    ensemble = set(mots)
    if "complexe" in ensemble:                 # les mots de la question d'abord
        genre = "complexe"
    elif "simple" in ensemble:
        genre = "simple"
    elif ensemble & {"bibliotheque", "cherche", "grabcad", "telecharge", "telecharger"}:
        genre = "complexe"
    elif ensemble & {"concois", "modelise", "piece", "fabrique", "dessine"}:
        genre = "simple"
    else:
        return None
    return "concevoir_piece", {"description": _DOUTE["description"], "type": genre}


def _router_bibliotheque(texte, mots, phrase):
    """« affiche le fichier telecharge » ; « cherche un modele de moteur sur GrabCAD »."""
    for prefixe in ("hey jarvis ", "jarvis ", "est ce que tu peux ", "tu peux ", "peux tu "):
        if texte.startswith(prefixe):
            texte = texte[len(prefixe):]
    mots = texte.split()
    if not mots:
        return None
    from core import cad_bibliotheque, fichiers_locaux
    # Un PDF, une video, une image... ne sont pas des modeles 3D : tools/fichiers.py.
    autres = {e.lstrip(".") for exts in fichiers_locaux.EXTENSIONS.values() for e in exts} | {
        "word", "document", "documents", "image", "images", "photo", "photos", "video",
        "videos", "film", "musique", "audio", "chanson"}
    if set(mots) & autres:
        return None
    chemin = cad_bibliotheque.chemin_dans_texte(phrase)
    if chemin is not None and mots[0] in _VERBES_AFFICHER and (
            chemin.is_dir() or chemin.suffix.lower() in cad_bibliotheque.EXTENSIONS + (".zip",)
            or cad_bibliotheque.explication_format(chemin)):
        return "afficher_fichier_3d", {"fichier": str(chemin)}
    if mots[0] in _VERBES_AFFICHER and set(mots) & _MOTS_TELECHARGE:
        # « affiche le moteur que j'ai telecharge » : les mots qui restent nomment le fichier.
        reste = [m for m in mots[1:] if (m not in _MOTS_TELECHARGE or m in (
            "step", "stp", "stl", "obj", "ply", "iges", "igs", "brep")) and m not in (
            "le", "la", "les", "l", "un", "une", "mon", "ma", "fichier", "modele", "que", "j",
            "ai", "tu", "as", "dernier", "derniere", "3d", "dans", "hud", "apercu", "moi", "m",
            "mes", "dossier", "fichiers", "l", "interface", "visualiseur", "affiche", "ouvre",
            "en", "du", "de", "des", "sur", "voir", "je", "viens", "de")]
        return "afficher_fichier_3d", {"fichier": " ".join(reste)}
    cherche = mots[0] in ("cherche", "chercher", "trouve", "trouver", "recherche") or (
        mots[0] in ("moi", "m") and len(mots) > 1 and mots[1] in ("cherche", "trouve"))
    if "grabcad" in mots or (cherche and ("3d" in mots or "bibliotheque" in mots
                                          or " modele 3d" in f" {texte}")):
        recherche = re.sub(r"\b(sur|dans) (grabcad|la bibliotheque)\b", " ", texte)
        recherche = re.sub(r"^(moi |m )?(cherche|chercher|trouve|trouver|recherche)( moi)?\s*", "",
                           recherche)
        return "chercher_modele_3d", {"recherche": " ".join(recherche.split())}
    return None


def _description(phrase):
    """La phrase d'origine (accents, unites, chiffres intacts), sans « Jarvis »."""
    return re.sub(r"^\s*(hey\s+)?jarvis[\s,:]*", "", str(phrase).strip(), flags=re.I)


# ------------------------------------------------------------------ dialogue apres l'apercu

_OUI = {"oui", "ouais", "ok", "okay", "parfait", "nickel", "impeccable", "super", "go", "valide",
        "validee", "valider", "exporte", "exporter"}
_OUI_DEBUTS = ("je valide", "c est bon", "c est valide", "c est parfait", "d accord", "vas y",
               "on valide", "tu peux valider", "tu peux exporter", "genere le step",
               "cree le step", "cree le fichier", "exporte le", "valide la", "valide le")
_NON = {"non", "nan", "pas", "attends", "annule"}
# Verbes qui ne peuvent viser que la piece affichee.
_MODIFS_CAO = {"rallonge", "rallonger", "raccourcis", "raccourcir", "agrandis", "agrandir",
               "elargis", "elargir", "epaissis", "epaissir", "amincis", "amincir", "perce",
               "percer", "arrondis", "chanfreine", "modifie", "modifier", "redimensionne",
               "allonge", "allonger", "retrecis", "affine", "corrige", "corriger"}
# Verbes generiques : seulement si la phrase parle de la piece (cote, trou, composant...).
_MODIFS_GENERIQUES = {"ajoute", "ajouter", "enleve", "enlever", "retire", "retirer", "supprime",
                      "mets", "met", "remplace", "change", "changer", "deplace", "deplacer",
                      "rends", "passe", "augmente", "diminue", "reduis", "reduire", "fais",
                      "double", "monte", "descends", "decale", "remets"}
_TERMES_CAO = {"mm", "millimetre", "millimetres", "cm", "diametre", "longueur", "largeur",
               "hauteur", "epaisseur", "trou", "trous", "vis", "piece", "tete", "pas", "filetage",
               "filet", "composant", "composants", "ecrou", "rondelle", "maquette", "cote",
               "cotes", "rayon", "angle", "conge", "conges", "chanfrein", "percage", "taraudage",
               "forme", "objet", "modele", "dimension", "dimensions", "taille"}


def _attend_validation():
    with _VERROU:
        t = _ETAT.get("attente_validation") or 0.0
        return _ETAT["statut"] == "pret" and t and time.time() - t < DELAI_VALIDATION


def _parle_de_la_piece(mots):
    termes = set(_TERMES_CAO)
    for p in (_SCRIPT.get("nomenclature") or {}).get("pieces", []):
        termes |= {m for m in re.sub(r"[^a-z0-9]+", " ", sans_accents(p["nom"].lower())).split()
                   if len(m) > 3}
    return bool(set(mots) & termes)


def _depuis_mot(phrase, mot):
    """La phrase d'origine a partir du premier mot `mot` (compare sans accents)."""
    for m in re.finditer(r"[^\W_]+", str(phrase)):
        if sans_accents(m.group().lower()) == mot:
            return str(phrase)[m.start():].strip()
    return mot


def _router_dialogue(texte, mots, phrase=""):
    """Reponses a « tu valides ? » et demandes de modification de la piece affichee."""
    if _ETAT["statut"] not in ("pret", "exporte") or _ETAT.get("mode") == "import":
        return None
    for prefixe in ("hey jarvis ", "jarvis "):
        if texte.startswith(prefixe):
            texte = texte[len(prefixe):]
    mots = texte.split()
    if not mots:
        return None
    modif = [i for i, m in enumerate(mots) if m in _MODIFS_CAO
             or (m in _MODIFS_GENERIQUES and _parle_de_la_piece(mots))]
    if modif and _ETAT["statut"] == "pret" and (_attend_validation() or mots[modif[0]] in _MODIFS_CAO):
        # « non, rallonge la vis de 10 mm » / « oui mais ajoute un trou » : on garde la consigne.
        return "modifier_piece", {"instruction": _depuis_mot(phrase, mots[modif[0]])
                                  if phrase else " ".join(mots[modif[0]:])}
    explicite = texte.startswith(_OUI_DEBUTS) or (
        mots[0] in ("valide", "exporte") and len(mots) <= 4)
    if explicite or (_attend_validation() and mots[0] in _OUI and len(mots) <= 6):
        return "valider_piece", {}
    if _attend_validation() and mots[0] in _NON and len(mots) <= 4:
        return "refuser_apercu", {}
    return None


@outil(
    nom="afficher_apercu_piece",
    description="Rouvre la fenetre d'apercu 3D de la piece CAO en cours. A utiliser pour "
                "'montre-moi la piece', 'rouvre l'apercu'.",
    final=True,
)
def afficher_apercu_piece() -> str:
    if _ETAT["statut"] == "vide":
        return "Il n'y a pas encore de piece a afficher."
    ouvrir_fenetre_apercu()
    return "J'ouvre l'apercu 3D."


# ------------------------------------------------------------------ test sans la voix

def main():
    """uv run python -m tools.cad "un support en L de 50 mm avec deux trous de 5 mm" """
    import sys
    description = " ".join(sys.argv[1:]).strip()
    if not description:
        print(__doc__)
        print('Usage : uv run python -m tools.cad "description de la piece"')
        return
    logging.basicConfig(level=logging.INFO, format="  %(message)s")
    from core import voix
    voix.definir_parleur(lambda t: print(f"  [Jarvis] {t}"))
    print(concevoir_piece(description))
    while _TACHE["fil"] is not None and _TACHE["fil"].is_alive():
        time.sleep(0.5)
    if _ETAT["statut"] != "pret":
        print("Echec :", _ETAT["message"])
        return
    print(f"\nApercu : {url_apercu()}")
    if input("Entree pour valider et exporter le STEP, q pour quitter : ").strip().lower() != "q":
        print(valider_piece())


if __name__ == "__main__":
    main()
