"""Atelier : Jarvis ecrit du code, l'execute dans un conteneur isole, lit le resultat.

« Jarvis, simule la chute d'un objet de 2 kg avec frottements et trace la courbe. »
Le modele ecrit le script, l'atelier l'execute et rend la sortie, les erreurs et les
fichiers produits (graphiques...). En cas d'erreur, le modele lit la trace et corrige :
c'est la boucle d'outils habituelle qui fait iterer.

Isolement (meme durcissement que la CAO, tools/cad.py) :
  - aucun reseau, systeme de fichiers en lecture seule, aucun privilege ;
  - memoire, processeur, nombre de processus et duree limites ;
  - seul un dossier de travail jetable est monte (donnees/atelier/<id>), rien d'autre
    de la machine n'est visible.
Sans Docker, l'atelier REFUSE : il ne retombe jamais sur une execution locale.
"""
import logging
import shutil
import subprocess
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from core.config import reglage

LOG = logging.getLogger("jarvis.atelier")

RACINE = Path(__file__).resolve().parent.parent
DOSSIER = RACINE / "donnees" / "atelier"
CODE_MAX = 20_000            # caracteres
SORTIE_MAX = 3_000           # caracteres de sortie rendus au modele
FICHIERS_MAX = 10
_SANS_FENETRE = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass
class Resultat:
    ok: bool
    sortie: str = ""
    erreur: str = ""
    fichiers: list = field(default_factory=list)   # chemins hote des fichiers produits
    dossier: Path = None


def image():
    return str(reglage("atelier.image", "jarvis-atelier") or "jarvis-atelier")


def delai():
    return max(5, min(int(reglage("atelier.delai", 60) or 60), 600))


def commande(travail, nom):
    """Ligne de commande du conteneur. Rien d'autre que /work n'est inscriptible."""
    return [
        "docker", "run", "--rm",
        "--name", nom,
        "--network", "none",                      # aucun acces reseau
        "--read-only",                            # systeme de fichiers en lecture seule...
        "--tmpfs", "/tmp:rw,size=256m",           # ...sauf un /tmp jetable
        "-e", "HOME=/tmp", "-e", "MPLCONFIGDIR=/tmp",
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--pids-limit", "128",
        "--memory", str(reglage("atelier.memoire", "1g") or "1g"),
        "--cpus", str(reglage("atelier.cpus", 2) or 2),
        "-v", f"{Path(travail).resolve()}:/work",
        "-w", "/work",
        image(),
        "python", "-u", "main.py",
    ]


def _inspecter_image():
    return subprocess.run(["docker", "image", "inspect", image()], capture_output=True,
                          timeout=20, creationflags=_SANS_FENETRE)


def _demon_absent(resultat):
    erreur = (resultat.stderr or b"").lower()
    return resultat.returncode != 0 and (b"daemon" in erreur or b"pipe" in erreur)


def pret():
    """(True, '') si Docker repond et que l'image existe, sinon (False, explication).
    Docker Desktop ferme est demarre : l'atelier ne doit pas echouer pour si peu."""
    if shutil.which("docker") is None:
        return False, "Docker n'est pas installe sur ce PC : l'atelier ne peut pas tourner."
    try:
        r = _inspecter_image()
        if _demon_absent(r):
            LOG.info("atelier : demarrage de Docker Desktop")
            subprocess.run(["docker", "desktop", "start"], capture_output=True,
                           timeout=120, creationflags=_SANS_FENETRE)
            r = _inspecter_image()
    except Exception:
        return False, "Docker ne repond pas : lance Docker Desktop."
    if r.returncode != 0:
        if _demon_absent(r):
            return False, "Docker Desktop n'a pas demarre."
        return False, (f"L'image {image()} est absente : construis-la avec "
                       "docker build -t jarvis-atelier docker/atelier")
    return True, ""


def _tronquer(texte, limite=SORTIE_MAX):
    texte = (texte or "").strip()
    return texte if len(texte) <= limite else "[...] " + texte[-limite:]


def executer(code, dossier_parent=None):
    """Execute `code` (Python) dans le conteneur. Renvoie un Resultat."""
    code = str(code or "")
    if not code.strip():
        return Resultat(False, erreur="Aucun code fourni.")
    if len(code) > CODE_MAX:
        return Resultat(False, erreur=f"Code trop long (plus de {CODE_MAX} caracteres).")
    ok, raison = pret()
    if not ok:
        return Resultat(False, erreur=raison)
    nom = f"jarvis-atelier-{uuid.uuid4().hex[:8]}"
    travail = Path(dossier_parent or DOSSIER) / nom
    travail.mkdir(parents=True, exist_ok=True)
    (travail / "main.py").write_text(code, encoding="utf-8")
    limite = delai()
    try:
        r = subprocess.run(commande(travail, nom), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=limite,
                           creationflags=_SANS_FENETRE)
    except subprocess.TimeoutExpired:
        subprocess.run(["docker", "kill", nom], capture_output=True, timeout=20,
                       creationflags=_SANS_FENETRE)
        return Resultat(False, erreur=f"Execution arretee apres {limite} s (boucle infinie ?).",
                        dossier=travail)
    fichiers = sorted(p for p in travail.iterdir()
                      if p.is_file() and p.name != "main.py")[:FICHIERS_MAX]
    LOG.info("atelier %s : code %s, %d fichier(s) produit(s)", nom, r.returncode, len(fichiers))
    if r.returncode == 0:
        return Resultat(True, sortie=_tronquer(r.stdout), fichiers=fichiers, dossier=travail)
    erreur = _tronquer(r.stderr or r.stdout) or f"Echec (code {r.returncode})."
    if r.returncode == 137:
        erreur = "Le script a depasse la memoire autorisee. " + erreur
    return Resultat(False, sortie=_tronquer(r.stdout, 1000), erreur=erreur,
                    fichiers=fichiers, dossier=travail)


def nettoyer(garder=20, dossier=None):
    """Ne garde que les `garder` derniers dossiers de travail."""
    racine = Path(dossier or DOSSIER)
    if not racine.exists():
        return 0
    dossiers = sorted((d for d in racine.iterdir() if d.is_dir()),
                      key=lambda d: d.stat().st_mtime, reverse=True)
    for d in dossiers[garder:]:
        shutil.rmtree(d, ignore_errors=True)
    return max(0, len(dossiers) - garder)
