"""Memoire des projets : statut, decisions datees, etapes. « Ou en est le drone ? »

Un projet est plus qu'une phrase : on y revient des semaines plus tard et on veut
retrouver ce qui a ete decide et ce qu'il reste a faire. Fichier local, lisible et
editable a la main : donnees/projets.json (non versionne).

    {"drone": {"nom": "Drone", "statut": "en cours", "description": "...",
               "cree": "2026-10-30", "maj": "2026-10-30",
               "decisions": [{"date": "2026-10-30", "texte": "moteurs 2306"}],
               "etapes": [{"texte": "commander le chassis", "fait": false}]}}
"""
import datetime as dt
import json
import threading
from pathlib import Path

from core.util import sans_accents

FICHIER = Path(__file__).resolve().parent.parent / "donnees" / "projets.json"
STATUTS = ("idee", "en cours", "en pause", "termine")
_VERROU = threading.Lock()


def _aujourdhui():
    return dt.date.today().isoformat()


def _cle(nom):
    mots = sans_accents(str(nom or "").lower()).replace("'", " ").split()
    mots = [m for m in mots if m not in ("le", "la", "les", "l", "mon", "ma", "mes", "projet")]
    return " ".join("".join(c for c in m if c.isalnum() or c == "-") for m in mots).strip()


def charger(fichier=None):
    chemin = Path(fichier or FICHIER)
    try:
        donnees = json.loads(chemin.read_text(encoding="utf-8"))
        return donnees if isinstance(donnees, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def sauver(projets, fichier=None):
    chemin = Path(fichier or FICHIER)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    temporaire = chemin.with_suffix(".tmp")
    temporaire.write_text(json.dumps(projets, ensure_ascii=False, indent=2), encoding="utf-8")
    temporaire.replace(chemin)          # ecriture atomique : jamais de fichier a moitie ecrit


def trouver(projets, nom):
    """Cle du projet designe par `nom` (« le drone », « Drone FPV »), ou None."""
    cle = _cle(nom)
    if not cle:
        return None
    if cle in projets:
        return cle
    if len(cle) < 3:                     # « a » ne doit pas designer « drone »
        return None
    candidats = [k for k in projets if cle in k or (len(k) >= 3 and k in cle)]
    return min(candidats, key=len) if candidats else None


def noter(nom, decision="", etape="", description="", statut="", fichier=None):
    """Cree le projet si besoin et y ajoute une decision, une etape, une description
    ou un statut. Renvoie une phrase de confirmation."""
    with _VERROU:
        projets = charger(fichier)
        cle = trouver(projets, nom) or _cle(nom)
        if not cle:
            return "Il me faut le nom du projet."
        nouveau = cle not in projets
        p = projets.setdefault(cle, {"nom": str(nom).strip(), "statut": "en cours",
                                     "description": "", "cree": _aujourdhui(),
                                     "decisions": [], "etapes": []})
        faits = []
        if description:
            p["description"] = description.strip()
            faits.append("description")
        if decision:
            p["decisions"].append({"date": _aujourdhui(), "texte": decision.strip()})
            faits.append("decision")
        if etape:
            p["etapes"].append({"texte": etape.strip(), "fait": False})
            faits.append("etape")
        if statut:
            s = sans_accents(statut.lower()).strip()
            if s not in STATUTS:
                return f"Statut inconnu : {statut}. Possibles : {', '.join(STATUTS)}."
            p["statut"] = s
            faits.append("statut")
        p["maj"] = _aujourdhui()
        sauver(projets, fichier)
    debut = f"Projet {p['nom']} cree" if nouveau else f"Projet {p['nom']} mis a jour"
    return debut + (f" ({', '.join(faits)})." if faits else ".")


def terminer_etape(nom, etape, fichier=None):
    """Coche l'etape qui contient `etape` (texte approchant)."""
    with _VERROU:
        projets = charger(fichier)
        cle = trouver(projets, nom)
        if cle is None:
            return f"Je ne connais pas de projet « {nom} »."
        cherche = sans_accents(etape.lower())
        for e in projets[cle]["etapes"]:
            if not e["fait"] and cherche in sans_accents(e["texte"].lower()):
                e["fait"] = True
                e["date"] = _aujourdhui()
                projets[cle]["maj"] = _aujourdhui()
                sauver(projets, fichier)
                return f"Etape « {e['texte']} » cochee."
    return f"Aucune etape en cours ne correspond a « {etape} »."


def etat(nom, fichier=None):
    """Ou en est le projet : statut, dernieres decisions, etapes restantes."""
    projets = charger(fichier)
    cle = trouver(projets, nom)
    if cle is None:
        connus = ", ".join(p["nom"] for p in projets.values()) or "aucun"
        return f"Je ne connais pas de projet « {nom} ». Projets connus : {connus}."
    p = projets[cle]
    morceaux = [f"{p['nom']} : {p['statut']}, mis a jour le {p.get('maj', p['cree'])}."]
    if p.get("description"):
        morceaux.append(p["description"].rstrip(".") + ".")
    if p["decisions"]:
        morceaux.append("Decisions : " + " ; ".join(
            f"{d['texte']} ({d['date']})" for d in p["decisions"][-5:]) + ".")
    restantes = [e["texte"] for e in p["etapes"] if not e["fait"]]
    faites = sum(1 for e in p["etapes"] if e["fait"])
    if restantes:
        morceaux.append(f"Reste a faire : {' ; '.join(restantes[:5])}.")
    if faites:
        morceaux.append(f"{faites} etape(s) faite(s).")
    return " ".join(morceaux)


def lister(fichier=None):
    projets = charger(fichier)
    if not projets:
        return "Aucun projet enregistre."
    return " ; ".join(f"{p['nom']} ({p['statut']})" for p in projets.values()) + "."


def supprimer(nom, fichier=None):
    with _VERROU:
        projets = charger(fichier)
        cle = trouver(projets, nom)
        if cle is None:
            return f"Je ne connais pas de projet « {nom} »."
        p = projets.pop(cle)
        sauver(projets, fichier)
    return f"Projet {p['nom']} supprime."


def texte_pour_systeme(fichier=None, limite=6):
    """Resume compact des projets actifs pour la consigne : nom, statut, prochaine etape."""
    projets = [p for p in charger(fichier).values() if p.get("statut") != "termine"]
    if not projets:
        return ""
    projets.sort(key=lambda p: p.get("maj", ""), reverse=True)
    lignes = []
    for p in projets[:limite]:
        suite = next((e["texte"] for e in p["etapes"] if not e["fait"]), "")
        lignes.append(f"- {p['nom']} ({p['statut']})" + (f", prochaine etape : {suite}" if suite else ""))
    return ("\n\nPROJETS EN COURS de l'utilisateur (outil projets pour le detail ; "
            "ne les recite pas spontanement) :\n" + "\n".join(lignes))
