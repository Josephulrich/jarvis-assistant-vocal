"""Aiguilleur : le modele comprend la phrase et choisit l'outil, avant toute action.

« Ecris-moi un code Python » et « ecris dans mes notes » contiennent le meme verbe : seul le
sens les separe. Le modele lit donc la demande et le fil de la conversation, puis dit quel
outil la realise, ou « aucun » s'il doit repondre lui-meme. Le modele de reponse ne recoit
ensuite que cet outil.

Confidentialite : une phrase portant un marqueur prive (mail, agenda, notes...) ne part
jamais au cloud. Le modele local choisit alors parmi les seuls outils prives : le mot
protege la phrase, il ne decide pas de l'outil. Le modele cloud ne recoit que la phrase et
la fin des echanges publics, jamais la memoire ni un resultat d'outil.

Sans reponse exploitable (reseau, quota, delai), choisir() rend None : les routes a mots-cles
de core.routage_intentions prennent le relais, Jarvis ne reste jamais muet.
"""
import json
import logging
import re
from dataclasses import dataclass

from core import registre, tache, tri_cloud
from core.config import OLLAMA_DEFAUT, adresse_locale, reglage

LOG = logging.getLogger("jarvis.aiguilleur")

AUCUN = "aucun"
# Outils qui ont leur propre chemin dans Jarvis : la decision reste aux routes dediees.
ROUTES_DEDIEES = {"capture_screen", "controle_pc_astra", "deleguer_a_hermes"}

CONSIGNE = """Tu es l'aiguilleur de Jarvis, un assistant vocal francais. Tu ne reponds pas a
l'utilisateur : tu comprends le SENS de sa demande et tu choisis l'outil qui la realise.

Regles :
- Juge le sens de la phrase entiere et le fil de la conversation, jamais un mot isole.
  « Ecris-moi un code Python » demande de rediger une reponse : c'est « aucun », pas une note.
  « Ecris dans mes notes » est une note. « Dessine un chat » est une image, « dessine un
  circuit » est un schema.
- « aucun » : l'assistant repond lui-meme, sans agir sur rien : culture, explication,
  redaction, code, traduction, conseil, conversation.
- Une question sur un fait recent ou qui change avec le temps : chercher_web, sauf si
  interroger_api couvre le sujet (anime, series, jeux, livres, Tempo, air, recettes, change, science).
- Une tache a calculer ou a produire qu'aucun outil ne couvre (dates, conversion, traitement de
  texte ou de donnees, fichier Excel, Word ou PDF, QR code) : atelier_python, jamais « aucun ».
- Une demande de musique ou de playlist, meme vague (« une playlist pour travailler », « propose-moi
  de la musique »), est une action : l'outil media, pas une conversation.
- prive = true seulement si la demande porte sur les donnees de l'utilisateur : ses mails, messages,
  agenda, finances, notes, fichiers, documents ou sa vie privee. Creer un PDF, un tableau ou un
  document sur un sujet general n'est pas prive.

Outils :
{catalogue}

Reponds uniquement par le JSON {{"outil": "<nom exact ou aucun>", "prive": true ou false}}."""


@dataclass
class Choix:
    outil: str
    prive: bool
    modele: str


def actif():
    return bool(reglage("aiguilleur.actif", False))


def modules_de(nom):
    """Modules d'un outil ou d'une facade."""
    outil = registre.get(nom)
    if outil is not None:
        return {outil.module}
    _, operations = registre.facades().get(nom, (None, {}))
    return {registre.get(reel).module for reel in operations.values() if registre.get(reel)}


def outils_de(nom):
    """Noms des outils reels derriere un outil ou une facade."""
    _, operations = registre.facades().get(nom, (None, {}))
    return set(operations.values()) or {nom}


def _catalogue(prives_seulement):
    schemas = registre.schemas_api(local_seulement=False, modules=None, avec_facades=True)
    if prives_seulement:
        schemas = [o for o in schemas if modules_de(o["name"]) & tri_cloud.MODULES_SENSIBLES]
    return {o["name"]: " ".join(str(o["description"]).split())[:110] for o in schemas}


def _contexte(historique):
    """Fin de la conversation publique : deux tours, sans resultat d'outil."""
    _, public = tri_cloud.trier(historique[:-1]) if len(historique) > 1 else (False, [])
    lignes = [f"{'Utilisateur' if m['role'] == 'user' else 'Jarvis'} : {m['content'][:200]}"
              for m in public if isinstance(m.get("content"), str)]
    return "\n".join(lignes[-4:])


def _nom_propre(brut, catalogue):
    """Nom exact : le modele ecrit parfois « listes.ajouter(lait) » ou « none »."""
    nom = re.split(r"[.:(\s]", str(brut or "").strip().lower(), maxsplit=1)[0]
    if nom in ("", AUCUN, "none", "null", "rien"):
        return AUCUN
    if nom in catalogue:
        return nom
    # Le modele nomme parfois l'operation ou l'outil derriere une facade (« ajouter », « noter »).
    return next((facade for facade, (_, operations) in registre.facades().items()
                 if facade in catalogue and (nom in operations or nom in operations.values())), None)


def _demander(modele, phrase, contexte, catalogue):
    import requests
    cloud = modele.endswith("cloud")
    liste = "\n".join(f"- {nom} : {texte}" for nom, texte in catalogue.items())
    from core.llm import couches_gpu, reflexion_ollama
    corps = {"model": modele, "stream": False, "format": "json", "think": reflexion_ollama(modele),
             "keep_alive": str(reglage("ollama.garder_charge", "30m") or "30m"),
             "messages": [{"role": "system", "content": CONSIGNE.format(catalogue=liste)},
                          {"role": "user", "content": (f"Conversation :\n{contexte}\n\n" if contexte else "")
                           + f"Demande : {phrase}"}],
             "options": {"temperature": 0, "num_predict": 300, "num_ctx": 16384,
                         **({} if cloud else couches_gpu())}}
    hote = adresse_locale(reglage("ollama.hote", OLLAMA_DEFAUT))
    delai = float(reglage("aiguilleur.delai", 8 if cloud else 20))
    reponse = requests.post(f"{hote}/api/chat", json=corps, timeout=delai)
    reponse.raise_for_status()
    return json.loads(reponse.json()["message"]["content"])


def choisir(phrase, historique=()):
    """Le Choix du modele pour cette phrase, ou None pour laisser faire les routes classiques."""
    phrase = str(phrase or "").strip()
    if not actif() or not phrase or tache.est_reprise(phrase) or tache.suite(phrase):
        return None                            # « recommence » vise la tache en cours
    prive_certain = tri_cloud.marqueur_prive(phrase)
    modele = str(reglage("ollama.modele", "") if prive_certain
                 else reglage("aiguilleur.modele", "gemma4:cloud") or "")
    from core.llm import est_cloud
    if est_cloud(modele) and not reglage("ollama.cerveau_cloud", False):
        return None                            # curseur sur local : la phrase ne part pas au cloud
    catalogue = _catalogue(prives_seulement=prive_certain)
    contexte = _contexte(list(historique))
    for essai in (1, 2):                       # un modele cloud rend parfois une reponse vide
        try:
            reponse = _demander(modele, phrase, contexte, catalogue)
            break
        except ValueError as erreur:
            LOG.info("aiguilleur : reponse illisible, essai %d (%s)", essai, str(erreur)[:80])
        except Exception as erreur:
            LOG.warning("aiguilleur indisponible (%s) : routes classiques", str(erreur)[:120])
            return None
    else:
        return None
    outil = _nom_propre(reponse.get("outil"), catalogue)
    if outil is None or outil in ROUTES_DEDIEES:
        LOG.info("aiguilleur : %r -> %r, routes classiques", phrase[:60], reponse.get("outil"))
        return None
    prive = prive_certain or bool(reponse.get("prive"))
    tri_cloud.noter_verdict(phrase, prive)
    LOG.info("aiguilleur : %r -> %s (prive=%s, %s)", phrase[:60], outil, prive, modele)
    return Choix(outil, prive, modele)
