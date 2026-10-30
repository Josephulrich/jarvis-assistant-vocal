"""Exécuteur de scripts Python : automatisation et calculs dynamiques en tâche de fond.

Quand une demande utilisateur ne correspond à aucun outil pré-défini de Jarvis,
cet outil permet au modèle d'écrire un script Python autonome, de l'enregistrer dans
donnees/scripts/ et de l'exécuter soit de manière synchrone (pour un résultat rapide),
soit en arrière-plan (pour une tâche de fond longue ou continue).

Sécurité :
- Niveau N2 : confirmation=True avant toute exécution de script.
- Jamais exposé via le serveur MCP externe (mcp_expose=False).
- Journalisation intégrale des scripts générés et des logs dans logs/scripts/.
"""
from __future__ import annotations

import datetime as dt
import logging
import os
import re
import subprocess
import sys
import threading
from pathlib import Path

from core.registre import outil
from core.util import sans_accents

LOG = logging.getLogger("jarvis.script_runner")

_RACINE = Path(__file__).resolve().parent.parent
_DOSSIER_SCRIPTS = _RACINE / "donnees" / "scripts"
_DOSSIER_LOGS = _RACINE / "logs" / "scripts"


def _slug(texte: str, longueur_max: int = 30) -> str:
    """Transforme un titre en nom de fichier compatible."""
    t = sans_accents(str(texte or "").lower())
    t = re.sub(r"[^a-z0-9]+", "_", t).strip("_")
    return t[:longueur_max] or "script"


def _annonce(args: dict) -> str:
    desc = str(args.get("description") or "cette tâche").strip()
    return f"Tu confirmes l'exécution du script Python pour {desc} ?"


@outil(
    nom="executer_script_python",
    description="Écrit et exécute un script Python DIRECTEMENT SUR LE PC, pour une automatisation "
                "qui doit agir sur la machine (fichiers, dossiers, applications) et qu'aucun autre "
                "outil ne couvre. Demande toujours confirmation. Pour un calcul, une simulation, "
                "des données ou un graphique, utilise plutôt atelier_python (isolé, sans risque). "
                "Le script est sauvegardé dans donnees/scripts/.",
    parametres={
        "type": "object",
        "properties": {
            "code": {
                "type": "string",
                "description": "Code Python complet, autonome et prêt à être exécuté.",
            },
            "description": {
                "type": "string",
                "description": "Brève description de ce que fait le script (ex: 'Calcul des intérêts', 'Nettoyage des fichiers').",
            },
            "arriere_plan": {
                "type": "boolean",
                "description": "Si vrai (défaut), lance le script en arrière-plan sans bloquer. Si faux, attend la fin et renvoie la sortie console.",
            },
        },
        "required": ["code", "description"],
    },
    confirmation=True,
    annonce=_annonce,
    lent=True,
    phrase_attente="Je lance le script.",
    mcp_expose=False,
    affichage="toujours",
)
def executer_script_python(code: str, description: str, arriere_plan: bool = True) -> str:
    """Enregistre le code Python et l'exécute avec Python de l'environnement."""
    code = str(code or "").strip()
    description = str(description or "").strip()
    if not code:
        return "Aucun code Python fourni."

    try:
        _DOSSIER_SCRIPTS.mkdir(parents=True, exist_ok=True)
        _DOSSIER_LOGS.mkdir(parents=True, exist_ok=True)

        horodatage = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        slug_nom = _slug(description)
        fichier_script = _DOSSIER_SCRIPTS / f"{horodatage}_{slug_nom}.py"
        fichier_log = _DOSSIER_LOGS / f"{horodatage}_{slug_nom}.log"

        fichier_script.write_text(code, encoding="utf-8")
        LOG.info("Script écrit dans %s (%d octets)", fichier_script, len(code))

        executable_python = sys.executable or "python"

        if arriere_plan:
            def _fond():
                with open(fichier_log, "w", encoding="utf-8", errors="replace") as f_out:
                    f_out.write(f"# Début du script {horodatage}_{slug_nom}.py à {dt.datetime.now().isoformat()}\n")
                    f_out.flush()
                    try:
                        p = subprocess.Popen(
                            [executable_python, str(fichier_script)],
                            stdout=f_out,
                            stderr=subprocess.STDOUT,
                            cwd=str(_RACINE),
                        )
                        p.wait()
                        f_out.write(f"\n# Fin d'exécution (code: {p.returncode}) à {dt.datetime.now().isoformat()}\n")
                    except Exception as err:
                        f_out.write(f"\n# Erreur d'exécution : {err}\n")

            t = threading.Thread(target=_fond, daemon=True, name=f"script_{slug_nom}")
            t.start()
            return (f"J'ai lancé le script en tâche de fond pour {description}. "
                    f"Les résultats sont enregistrés dans {fichier_log.name}.")

        # Exécution synchrone (attend la fin avec timeout)
        try:
            res = subprocess.run(
                [executable_python, str(fichier_script)],
                capture_output=True,
                text=True,
                timeout=25,
                cwd=str(_RACINE),
                encoding="utf-8",
                errors="replace",
            )
            sortie_combinee = (
                f"# STDOUT :\n{res.stdout}\n"
                f"# STDERR :\n{res.stderr}\n"
                f"# Code retour : {res.returncode}\n"
            )
            fichier_log.write_text(sortie_combinee, encoding="utf-8")

            if res.returncode == 0:
                sortie = res.stdout.strip()
                if sortie:
                    apercu = sortie[:250].replace("\n", " ; ")
                    return f"Script terminé avec succès. Résultat : {apercu}"
                return f"Script terminé avec succès pour {description}."

            erreur = (res.stderr.strip() or res.stdout.strip())[:250].replace("\n", " ")
            return f"Le script a échoué avec l'erreur : {erreur}"
        except subprocess.TimeoutExpired:
            return f"Le script pour {description} prend trop de temps (> 25 secondes) et a été interrompu."
    except Exception as e:
        LOG.exception("Erreur lors de l'exécution du script Python")
        return f"Impossible d'exécuter le script : {str(e)[:120]}"

