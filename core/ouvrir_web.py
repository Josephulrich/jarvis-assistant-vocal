"""Ouverture d'une page web dans le navigateur choisi (reglage navigateur.prefere).

« brave » (defaut) : Brave, s'il est installe, sinon le navigateur par defaut du
systeme. « firefox » : nouvel onglet Firefox s'il est installe. « systeme » :
toujours le navigateur par defaut. Les fenetres propres a Jarvis (HUD, cockpit en
mode application) et le Brave pilote pour lire ou agir sur une page ne passent
pas par ici, mais trouvent Brave avec brave_exe().
"""
import os
import shutil
import subprocess
import webbrowser
from pathlib import Path

from core.config import reglage

_BRAVE = (r"%ProgramFiles%\BraveSoftware\Brave-Browser\Application\brave.exe",
          r"%ProgramFiles(x86)%\BraveSoftware\Brave-Browser\Application\brave.exe",
          r"%LocalAppData%\BraveSoftware\Brave-Browser\Application\brave.exe")
_FIREFOX = (r"%ProgramFiles%\Mozilla Firefox\firefox.exe",
            r"%ProgramFiles(x86)%\Mozilla Firefox\firefox.exe",
            r"%LocalAppData%\Mozilla Firefox\firefox.exe")


def navigateur_prefere():
    return str(reglage("navigateur.prefere", "brave") or "systeme").strip().lower()


def _premier_existant(reglage_exe, nom, emplacements):
    candidats = [str(reglage(reglage_exe, "") or ""), shutil.which(nom) or ""]
    candidats += [os.path.expandvars(p) for p in emplacements]
    return next((c for c in candidats if c and "%" not in c and Path(c).is_file()), None)


def brave_exe():
    """Chemin de brave.exe (reglage navigateur.brave_exe, PATH, emplacements standards)."""
    return _premier_existant("navigateur.brave_exe", "brave", _BRAVE)


def firefox_exe():
    """Chemin de firefox.exe (reglage navigateur.firefox_exe, PATH, emplacements standards)."""
    return _premier_existant("navigateur.firefox_exe", "firefox", _FIREFOX)


def _lancer(commande):
    try:
        subprocess.Popen(commande, close_fds=True,
                         creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
        return True
    except OSError:
        return False


def ouvrir_url(url):
    """Ouvre url dans un nouvel onglet. Renvoie True si l'ouverture est partie."""
    prefere = navigateur_prefere()
    if prefere == "brave":
        exe = brave_exe()
        if exe and _lancer([exe, url]):     # Brave ouvre l'URL dans un nouvel onglet
            return True
    elif prefere == "firefox":
        exe = firefox_exe()
        if exe and _lancer([exe, "-new-tab", url]):
            return True
    return bool(webbrowser.open_new_tab(url))


def nom_navigateur():
    """Nom du navigateur qui s'ouvrira, sinon « ton navigateur »."""
    prefere = navigateur_prefere()
    if prefere == "brave" and brave_exe():
        return "Brave"
    if prefere == "firefox" and firefox_exe():
        return "Firefox"
    return "ton navigateur"
