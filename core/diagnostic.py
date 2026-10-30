"""Diagnostic des systemes : « Jarvis, etat des systemes ? ».

Chaque controle renvoie un Controle(nom, statut, detail). Les statuts :
  ok         : rien a signaler ;
  attention  : ca marche, mais quelque chose merite d'etre su (RAM pleine, lenteur) ;
  panne      : une partie ne repond pas (modele injoignable) ;
  inactif    : non configure, ce n'est pas un probleme.
Un controle qui plante devient « attention » avec son erreur : le diagnostic lui-meme
ne tombe jamais. Rien de personnel n'est lu (pas de contenu de journal ni de memoire).

Les latences (transcription, modele, premier son) sont gardees en memoire par
noter(), appele par la boucle de dialogue.
"""
import collections
import logging
import statistics
from dataclasses import dataclass
from pathlib import Path

from core.config import OLLAMA_DEFAUT, adresse_locale, reglage

LOG = logging.getLogger("jarvis.diagnostic")
RACINE = Path(__file__).resolve().parent.parent

OK, ATTENTION, PANNE, INACTIF = "ok", "attention", "panne", "inactif"

# ------------------------------------------------------------------ mesures

_MESURES = collections.defaultdict(lambda: collections.deque(maxlen=50))


def noter(nom, secondes):
    """Enregistre une duree (« stt », « llm », « premier_son »)."""
    try:
        _MESURES[nom].append(float(secondes))
    except (TypeError, ValueError):
        pass


def mediane(nom):
    """Mediane des dernieres mesures, ou None s'il n'y en a pas encore."""
    valeurs = _MESURES.get(nom)
    return statistics.median(valeurs) if valeurs else None


def reinitialiser_mesures():
    _MESURES.clear()


# ------------------------------------------------------------------ controles

@dataclass
class Controle:
    nom: str
    statut: str
    detail: str


def _secondes(s):
    return f"{s:.1f} s".replace(".", ",")


def controle_cerveau():
    from core.llm import llm
    from core.routage import mode_actuel
    fournisseur = llm()
    modele = getattr(fournisseur, "modele", "") or "?"
    mode = mode_actuel()
    if fournisseur.nom != "Ollama":
        if not fournisseur.disponible():
            return Controle("cerveau", PANNE, f"{fournisseur.nom} : clé absente, je ne peux pas réfléchir.")
        return Controle("cerveau", OK, f"{fournisseur.nom} {modele} (mode {mode}).")
    import requests
    hote = adresse_locale(reglage("ollama.hote", OLLAMA_DEFAUT))
    try:
        charges = requests.get(f"{hote}/api/ps", timeout=2).json().get("models", [])
    except Exception:
        return Controle("cerveau", PANNE, "Ollama ne répond pas : lance « ollama serve ».")
    if any(str(m.get("name", "")).startswith(modele) for m in charges):
        return Controle("cerveau", OK, f"{modele} en local, chargé en mémoire graphique.")
    return Controle("cerveau", ATTENTION,
                    f"{modele} n'est pas chargé : la prochaine réponse sera lente.")


def controle_voix():
    from core.tts import tts
    nom = tts().nom
    voulu = str(reglage("tts.moteur", "auto") or "auto").lower()
    if nom.lower().startswith("windows") and voulu not in ("auto", "windows"):
        return Controle("voix", ATTENTION, f"repli sur la voix Windows (voulu : {voulu}).")
    return Controle("voix", OK, f"{nom}.")


def controle_reactivite(seuil=3.0):
    premier, stt = mediane("premier_son"), mediane("stt")
    if premier is None:
        detail = "pas encore de mesure dans cette session"
        if stt is not None:
            detail += f" ; transcription {_secondes(stt)}"
        return Controle("reactivite", OK, detail + ".")
    detail = f"premier son en {_secondes(premier)} en moyenne"
    if stt is not None:
        detail += f", transcription {_secondes(stt)}"
    return Controle("reactivite", ATTENTION if premier > seuil else OK, detail + ".")


def controle_machine():
    from core.telemetrie import recuperer_telemetrie
    t = recuperer_telemetrie()
    alertes, morceaux = [], [f"processeur {t['cpu']['percent']:.0f} %",
                             f"mémoire vive {t['ram']['percent']:.0f} %"]
    if t["ram"]["percent"] >= 90:
        alertes.append(f"la mémoire vive est à {t['ram']['percent']:.0f} %")
    for gpu in t["gpus"][:1]:
        morceaux.append(f"carte graphique {gpu['mem_percent']:.0f} % de mémoire")
        if gpu["mem_percent"] >= 97:
            alertes.append("la mémoire graphique est pleine")
        if gpu.get("temp") is not None:
            morceaux.append(f"{gpu['temp']} degrés")
            if gpu["temp"] >= 85:
                alertes.append(f"la carte graphique chauffe ({gpu['temp']} degrés)")
    detail = ", ".join(morceaux) + "."
    return Controle("machine", ATTENTION if alertes else OK,
                    ("; ".join(alertes) + ". " if alertes else "") + detail)


def controle_disque(minimum_go=10):
    import shutil
    libre = shutil.disk_usage(RACINE).free / 1024 ** 3
    return Controle("disque", ATTENTION if libre < minimum_go else OK,
                    f"{libre:.0f} Go libres.")


def controle_budget():
    from core import budget
    e = budget.etat()
    cout = f"{e['total_jour']:.2f} €".replace(".", ",")
    if e["plafond_jour"]:
        statut = ATTENTION if e["pct_jour"] >= 0.8 else OK
        return Controle("budget", statut, f"{cout} aujourd'hui, {e['pct_jour']:.0%} du plafond.")
    return Controle("budget", OK, f"{cout} aujourd'hui.")


def controle_hermes():
    if not (reglage("hermes.api_key", "") or reglage("hermes.api_key_file", "")):
        return Controle("hermes", INACTIF, "non configuré.")
    from tools import deleguer_a_hermes as hermes
    import requests
    base = adresse_locale(reglage("hermes.api_url", "http://127.0.0.1:8642"))
    try:
        requests.get(base, timeout=1.5)
    except Exception:
        return Controle("hermes", PANNE, "injoignable.")
    taches = hermes.taches_en_cours()
    return Controle("hermes", OK, f"en ligne, {taches} tâche(s) en cours.")


def controle_journal(fenetre_s=3600, fichier=None):
    """Nombre d'erreurs journalisees dans la derniere heure (sans en lire le contenu)."""
    import datetime as dt
    chemin = Path(fichier) if fichier else RACINE / "logs" / "jarvis.log"
    if not chemin.exists():
        return Controle("journal", OK, "aucun journal.")
    limite = (dt.datetime.now() - dt.timedelta(seconds=fenetre_s)).strftime("%Y-%m-%d %H:%M:%S")
    with chemin.open("rb") as f:
        f.seek(0, 2)
        f.seek(max(0, f.tell() - 400_000))
        lignes = f.read().decode("utf-8", "replace").splitlines()
    erreurs = sum(1 for ligne in lignes
                  if ligne[:19] >= limite and ("  ERROR  " in ligne or "  CRITICAL  " in ligne))
    if erreurs:
        return Controle("journal", ATTENTION, f"{erreurs} erreur(s) dans la dernière heure.")
    return Controle("journal", OK, "aucune erreur dans la dernière heure.")


CONTROLES = (controle_cerveau, controle_voix, controle_reactivite, controle_machine,
             controle_disque, controle_budget, controle_hermes, controle_journal)


def bilan(controles=CONTROLES):
    resultats = []
    for controle in controles:
        nom = controle.__name__.replace("controle_", "")
        try:
            resultats.append(controle())
        except Exception as e:
            LOG.warning("diagnostic : controle %s en echec (%s)", nom, e)
            resultats.append(Controle(nom, ATTENTION, f"vérification impossible ({type(e).__name__})."))
    return resultats


# ------------------------------------------------------------------ restitution

_LIBELLES = {"cerveau": "le modèle", "voix": "la voix", "reactivite": "la réactivité",
             "machine": "la machine", "disque": "le disque", "budget": "le budget",
             "hermes": "Hermes", "journal": "le journal"}


def phrase(resultats):
    """Synthese parlee, courte : l'essentiel d'abord, les problemes ensuite."""
    pannes = [r for r in resultats if r.statut == PANNE]
    attentions = [r for r in resultats if r.statut == ATTENTION]
    reactivite = next((r for r in resultats if r.nom == "reactivite"), None)
    budget = next((r for r in resultats if r.nom == "budget"), None)
    if not pannes and not attentions:
        texte = "Tous les systèmes sont opérationnels."
    elif pannes:
        texte = f"{len(pannes)} système(s) en panne : " + " ; ".join(
            f"{_LIBELLES.get(r.nom, r.nom)}, {r.detail.rstrip('.')}" for r in pannes) + "."
    else:
        texte = "Systèmes opérationnels, avec un point d'attention." if len(attentions) == 1 \
            else f"Systèmes opérationnels, avec {len(attentions)} points d'attention."
    for r in attentions:
        texte += f" {_LIBELLES.get(r.nom, r.nom).capitalize()} : {r.detail}"
    if reactivite and reactivite.statut == OK and "moyenne" in reactivite.detail:
        texte += f" Réactivité : {reactivite.detail}"
    if budget and budget.statut == OK:
        texte += f" Coût : {budget.detail}"
    return " ".join(texte.split())


def detail(resultats):
    """Tableau ecrit, une ligne par systeme (HUD, console)."""
    marques = {OK: "OK", ATTENTION: "ATTENTION", PANNE: "PANNE", INACTIF: "-"}
    return "\n".join(f"{marques[r.statut]:9s} {r.nom:10s} {r.detail}" for r in resultats)
