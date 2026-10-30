"""Suivi local des sessions de travail et export CSV."""
from __future__ import annotations

import csv
import sqlite3
import threading
from contextlib import closing
from datetime import datetime
from pathlib import Path

_RACINE = Path(__file__).resolve().parent.parent
FICHIER_DB = _RACINE / "donnees" / "suivi_temps.sqlite"
FICHIER_CSV = _RACINE / "donnees" / "suivi_temps.csv"
_VERROU = threading.Lock()


def _connexion():
    FICHIER_DB.parent.mkdir(parents=True, exist_ok=True)
    base = sqlite3.connect(FICHIER_DB, timeout=5)
    base.execute("""CREATE TABLE IF NOT EXISTS sessions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        client TEXT NOT NULL,
        debut TEXT NOT NULL,
        fin TEXT
    )""")
    return base


def session_active() -> dict | None:
    with _VERROU, closing(_connexion()) as base, base:
        ligne = base.execute(
            "SELECT id, client, debut FROM sessions WHERE fin IS NULL ORDER BY id DESC LIMIT 1"
        ).fetchone()
    if not ligne:
        return None
    return {"id": ligne[0], "client": ligne[1], "debut": ligne[2]}


def demarrer(client: str) -> dict:
    client = " ".join(str(client or "").split()).strip()
    if not client or len(client) > 160 or any(ord(c) < 32 for c in client):
        raise ValueError("Indique un nom de client valide (1 à 160 caractères).")
    with _VERROU, closing(_connexion()) as base, base:
        active = base.execute(
            "SELECT id, client, debut FROM sessions WHERE fin IS NULL ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if active:
            return {"deja_active": True, "client": active[1], "debut": active[2]}
        debut = datetime.now().astimezone().isoformat(timespec="seconds")
        curseur = base.execute(
            "INSERT INTO sessions (client, debut) VALUES (?, ?)", (client, debut))
        return {"deja_active": False, "id": curseur.lastrowid, "client": client, "debut": debut}


def terminer() -> dict | None:
    fin = datetime.now().astimezone().isoformat(timespec="seconds")
    with _VERROU, closing(_connexion()) as base, base:
        ligne = base.execute(
            "SELECT id, client, debut FROM sessions WHERE fin IS NULL ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if not ligne:
            return None
        base.execute("UPDATE sessions SET fin=? WHERE id=?", (fin, ligne[0]))
    debut_dt = datetime.fromisoformat(ligne[2])
    fin_dt = datetime.fromisoformat(fin)
    return {
        "id": ligne[0], "client": ligne[1], "debut": ligne[2], "fin": fin,
        "secondes": max(0, round((fin_dt - debut_dt).total_seconds())),
    }


def exporter_csv() -> tuple[Path, int]:
    with _VERROU, closing(_connexion()) as base, base:
        lignes = base.execute(
            "SELECT client, debut, fin FROM sessions WHERE fin IS NOT NULL ORDER BY debut"
        ).fetchall()
    FICHIER_CSV.parent.mkdir(parents=True, exist_ok=True)
    temporaire = FICHIER_CSV.with_suffix(".csv.tmp")
    with temporaire.open("w", newline="", encoding="utf-8-sig") as fichier:
        ecrivain = csv.writer(fichier)
        ecrivain.writerow(("client", "debut", "fin", "minutes", "heures"))
        for client, debut, fin in lignes:
            secondes = max(
                0, round((datetime.fromisoformat(fin) - datetime.fromisoformat(debut)).total_seconds()))
            ecrivain.writerow((client, debut, fin, round(secondes / 60, 2),
                               round(secondes / 3600, 4)))
    temporaire.replace(FICHIER_CSV)
    return FICHIER_CSV, len(lignes)
