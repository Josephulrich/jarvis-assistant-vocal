"""Sortir sur internet sans se devoiler, quand le curseur du cerveau est sur local.

Chiffrer ne suffit pas : HTTPS cache deja le contenu pendant le trajet, mais le service
doit lire ta recherche pour y repondre. Ce qui fuite, c'est qui tu es. On agit donc sur :
  - l'adresse IP : tout passe par Tor (conteneur local, voir docker/tor), DNS compris ;
  - l'empreinte : client neuf a chaque appel, sans cookie, sans cle, en-tetes generiques ;
  - le contenu : mail, telephone, IBAN, carte et ton nom sont retires avant l'envoi ;
  - le lieu : coordonnees arrondies a environ 1 km ;
  - les services qui t'identifient : refuses.
Sans Tor, l'appel est REFUSE : jamais de repli silencieux sur une connexion directe.
"""
import logging
import re
import shutil
import socket
import subprocess
import time

import httpx

from core.config import reglage

LOG = logging.getLogger("jarvis.anonymat")

CONTENEUR = "jarvis-tor"
IMAGE = "jarvis-tor"
EN_TETES = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; rv:128.0) Gecko/20100101 Firefox/128.0",
            "Accept": "application/json, text/plain, */*", "Accept-Language": "en-US,en;q=0.5"}
_SANS_FENETRE = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_PRET = {"jusqu": 0.0}
MOTIFS = (("adresse mail", re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")),
          ("IBAN", re.compile(r"\b[A-Z]{2}\d{2}(?:[ -]?[A-Z0-9]{4}){2,7}(?:[ -]?[A-Z0-9]{1,4})?\b")),
          ("téléphone", re.compile(r"(?<![\d.])(?:\+33[ .-]?|0)[1-9](?:[ .-]?\d{2}){4}(?![\d.])")))


def actif():
    """Curseur sur local, ou anonymat force partout dans config.yaml."""
    return not reglage("ollama.cerveau_cloud", False) or bool(reglage("anonymat.toujours", False))


def adresse_proxy():
    hote, port = str(reglage("anonymat.hote", "127.0.0.1")), int(reglage("anonymat.port", 9050))
    return f"socks5://{hote}:{port}"


_CARTE = re.compile(r"\b\d(?:[ -]?\d){14,15}\b")


def _luhn(chiffres):
    """Cle de controle d'une carte : un code-barres ou un numero de commande n'y passe pas."""
    total = 0
    for rang, chiffre in enumerate(reversed(chiffres)):
        valeur = int(chiffre) * (2 if rang % 2 else 1)
        total += valeur - 9 if valeur > 9 else valeur
    return total % 10 == 0


def nettoyer(texte):
    """(texte sans donnee personnelle, noms de ce qui a ete retire)."""
    texte, retires = str(texte or ""), []
    for nom, motif in MOTIFS:
        texte, combien = motif.subn(" ", texte)
        if combien:
            retires.append(nom)
    cartes = [m.group() for m in _CARTE.finditer(texte) if _luhn(re.sub(r"\D", "", m.group()))]
    for carte in cartes:
        texte = texte.replace(carte, " ")
    if cartes:
        retires.append("carte bancaire")
    for cle in ("assistant.prenom_utilisateur", "anonymat.nom"):
        identite = str(reglage(cle, "") or "").strip()
        if len(identite) >= 3:
            texte, combien = re.subn(rf"\b{re.escape(identite)}\b", " ", texte, flags=re.I)
            if combien:
                retires.append("ton nom")
    return " ".join(texte.split()), retires


def arrondir(coordonnee):
    return round(float(coordonnee), 2)


def _port_ouvert():
    try:
        with socket.create_connection((str(reglage("anonymat.hote", "127.0.0.1")),
                                       int(reglage("anonymat.port", 9050))), timeout=1):
            return True
    except OSError:
        return False


def _docker(*arguments, delai=30):
    return subprocess.run(["docker", *arguments], capture_output=True, timeout=delai,
                          creationflags=_SANS_FENETRE)


def _demarrer():
    """Lance le conteneur Tor, en demarrant Docker Desktop s'il le faut."""
    if shutil.which("docker") is None:
        return "Docker n'est pas installé"
    if _docker("info", delai=20).returncode != 0:
        _docker("desktop", "start", delai=120)
    if _docker("start", CONTENEUR).returncode == 0:
        return ""
    if _docker("image", "inspect", IMAGE).returncode != 0:
        return "l'image Tor n'est pas construite (docker build -t jarvis-tor docker/tor)"
    lancement = _docker("run", "-d", "--name", CONTENEUR, "--restart", "unless-stopped",
                        "-p", f"127.0.0.1:{int(reglage('anonymat.port', 9050))}:9050",
                        "--cap-drop", "ALL", "--read-only", "--tmpfs", "/tmp",
                        "-v", f"{CONTENEUR}:/var/lib/tor",   # garde l'annuaire Tor : redemarrage rapide
                        "--security-opt", "no-new-privileges", IMAGE)
    return "" if lancement.returncode == 0 else "le conteneur Tor n'a pas démarré"


def assurer_tor(attente=150):
    """(True, '') quand un circuit Tor fonctionne, sinon (False, raison en clair)."""
    if time.monotonic() < _PRET["jusqu"] and _port_ouvert():
        return True, ""
    try:
        raison = "" if _port_ouvert() else _demarrer()
    except (OSError, subprocess.SubprocessError) as erreur:
        LOG.warning("Tor : %s", erreur)
        raison = "Docker ne répond pas"
    if raison:
        return False, raison
    limite = time.monotonic() + attente
    while time.monotonic() < limite:
        try:
            with httpx.Client(proxy=adresse_proxy(), timeout=15, headers=EN_TETES) as client:
                if client.get("https://check.torproject.org/api/ip").json().get("IsTor"):
                    _PRET["jusqu"] = time.monotonic() + 300
                    return True, ""
        except (httpx.HTTPError, ValueError):
            time.sleep(2)                 # Tor construit encore son premier circuit
    return False, "le réseau Tor ne répond pas"


def client(delai=15, anonyme=None):
    """Client HTTP neuf : aucun cookie ne survit, aucune variable d'environnement n'est lue."""
    passe_par_tor = actif() if anonyme is None else anonyme
    return httpx.Client(proxy=adresse_proxy() if passe_par_tor else None, headers=EN_TETES,
                        timeout=delai * (3 if passe_par_tor else 1), follow_redirects=True, trust_env=False)
