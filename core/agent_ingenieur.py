"""Agent ingenieur : un grand modele pilote des logiciels reels (serveurs MCP) en plusieurs
etapes jusqu'au resultat.

Le modele conversationnel local (4B) est trop petit pour concevoir un schema ou une piece.
Ici, un grand modele (gpt-oss 20B en local par defaut, via le meme Ollama que le
reste de Jarvis) recoit l'objectif, la methode du metier et les outils d'un serveur MCP
(KiCad, FreeCAD...). Il enchaine les appels, lit les resultats et les erreurs, corrige, et
s'arrete quand le livrable existe. Il ne s'arrete jamais sur « echec » : la consigne lui
impose de reessayer autrement, puis de livrer le meilleur resultat obtenu.
"""
import json
import logging
import time

from core.config import OLLAMA_DEFAUT, adresse_locale, reglage

LOG = logging.getLogger("jarvis.agent")

# Local par defaut : tout reste sur le PC. « gpt-oss:120b-cloud » (Ollama Cloud) reste
# possible par la config agent.modele, en exception assumee.
MODELE_DEFAUT = "gpt-oss:20b"

_REGLES = (
    "Tu es l'agent ingenieur de Jarvis. Tu travailles avec de VRAIS logiciels via les outils "
    "fournis : appelle-les, lis attentivement leurs resultats et leurs erreurs, corrige et "
    "recommence jusqu'a obtenir le livrable. Ne demande rien a l'utilisateur : fais des "
    "hypotheses d'ingenieur raisonnables (valeurs normalisees, composants courants) et "
    "note-les. N'invente jamais un resultat d'outil. Tout nombre (valeur de composant, "
    "frequence, courant, dimension) vient d'un outil de calcul s'il en existe un, jamais de "
    "ta tete. Quand le livrable est pret (ou apres "
    "avoir epuise les approches), reponds SANS appel d'outil par un compte rendu en francais, "
    "en 2 a 4 phrases : ce qui a ete produit, les valeurs ou choix cles, les hypotheses, et "
    "le chemin du fichier produit."
)


def modele():
    return str(reglage("agent.modele", MODELE_DEFAUT) or MODELE_DEFAUT)


def modele_local_installe():
    """Le grand modele est un modele local present dans Ollama (pas un modele cloud)."""
    import requests
    nom = modele()
    if nom.endswith("-cloud"):
        return False
    try:
        r = requests.get(f"{adresse_locale(reglage('ollama.hote', OLLAMA_DEFAUT))}/api/tags", timeout=5)
        noms = {m.get("name") for m in r.json().get("models", [])}
        return nom in noms or f"{nom}:latest" in noms
    except Exception:
        return False


def disponible():
    """Le grand modele repond (compte Ollama connecte, quota non epuise)."""
    import requests
    try:
        r = requests.post(f"{adresse_locale(reglage('ollama.hote', OLLAMA_DEFAUT))}/api/chat", timeout=180, json={
            "model": modele(), "messages": [{"role": "user", "content": "OK ?"}],
            "stream": False, "options": {"num_predict": 1}})
        return r.status_code == 200 and not r.json().get("error")
    except Exception:
        return False


def _chat(messages, outils, nom_modele=None):
    import requests
    from core.llm import couches_gpu
    meme_modele = (nom_modele or modele()) == str(reglage("ollama.modele", "") or "")
    hote = adresse_locale(reglage("ollama.hote", OLLAMA_DEFAUT))
    r = requests.post(f"{hote}/api/chat", timeout=int(reglage("agent.delai_appel", 600)), json={
        "model": nom_modele or modele(), "messages": messages, "tools": outils, "stream": False,
        "think": str(reglage("agent.raisonnement", "low")),
        "keep_alive": str(reglage("ollama.garder_charge", "30m") or "30m"),
        # 4 096 jetons par defaut : trop court pour les outils + la methode + les resultats
        "options": {"temperature": 0.2, "num_ctx": int(reglage("agent.contexte", 16384)),
                    **(couches_gpu() if meme_modele else {})}})
    donnees = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if r.status_code != 200 or donnees.get("error"):
        raise RuntimeError(donnees.get("error") or f"HTTP {r.status_code}")
    return donnees.get("message") or {}


def resoudre(objectif, serveur, methode="", outils_autorises=None, etapes_max=None, notifier=None,
             livrable=None):
    """Fait travailler le grand modele avec les outils du serveur MCP jusqu'au livrable.

    livrable : fonction qui dit si le livrable existe ; tant qu'il manque, l'agent qui
    voudrait s'arreter est relance (deux fois au plus) au lieu de rendre un vide.
    Renvoie {"ok", "texte", "journal": [(outil, arguments, extrait du resultat)]}."""
    relances = 0
    etapes_max = int(etapes_max or reglage("agent.etapes_max", 30))
    outils = serveur.outils(outils_autorises)
    messages = [{"role": "system", "content": _REGLES + ("\n\nMETHODE :\n" + methode if methode else "")},
                {"role": "user", "content": objectif}]
    journal = []
    debut = time.monotonic()
    actuel = modele()
    for etape in range(1, etapes_max + 1):
        msg = None
        for essai in range(3):
            try:
                msg = _chat(messages, outils, actuel)
                break
            except Exception as e:
                # erreur passagere (serveur 500, reseau) : on reessaie, puis repli local
                LOG.warning("agent: modele %s en echec (%s), essai %d", actuel, e, essai + 1)
                secours = str(reglage("agent.modele_secours", MODELE_DEFAUT) or MODELE_DEFAUT)
                if essai == 1 and secours != actuel:
                    LOG.warning("agent: repli sur le modele local %s", secours)
                    actuel = secours
                else:
                    time.sleep(2)
        if msg is None:
            return {"ok": False, "texte": f"Le modele ({actuel}) ne repond pas.", "journal": journal}
        appels = msg.get("tool_calls") or []
        messages.append({"role": "assistant", "content": msg.get("content") or "",
                         **({"tool_calls": appels} if appels else {})})
        etat = livrable() if (not appels and livrable is not None) else True
        if etat is not True and relances < 3 and etape < etapes_max:
            relances += 1
            LOG.info("agent: arret sans livrable conforme, relance %d (%s)", relances, etat)
            messages.append({"role": "user", "content": (
                (etat if isinstance(etat, str) else "Le livrable n'existe pas encore.")
                + " Appelle l'outil qui le produit (compiler_schema, ou appliquer_montage s'il "
                "contient tout ce qui est demande) avec une conception complete, puis corrige "
                "jusqu'a « OK ». Continue maintenant.")})
            continue
        if not appels:
            texte = (msg.get("content") or "").strip()
            LOG.info("agent: termine en %d etapes, %.0f s", etape, time.monotonic() - debut)
            return {"ok": bool(journal), "texte": texte, "journal": journal}
        for appel in appels:
            fonction = appel.get("function") or {}
            nom = fonction.get("name", "")
            arguments = fonction.get("arguments") or {}
            if isinstance(arguments, str):
                try:
                    arguments = json.loads(arguments)
                except ValueError:
                    arguments = {}
            if notifier:
                notifier(etape, nom)
            try:
                resultat = serveur.appeler(nom, arguments)
            except Exception as e:                    # l'erreur est une information : on la rend
                resultat = f"ERREUR de l'outil : {e}"
            LOG.info("agent: etape %d %s -> %s", etape, nom, resultat[:160].replace("\n", " "))
            journal.append((nom, arguments, resultat[:500]))
            messages.append({"role": "tool", "content": resultat[:8000], "tool_name": nom})
    return {"ok": bool(journal), "texte": "Nombre d'etapes maximal atteint ; voici ou j'en suis.",
            "journal": journal}
