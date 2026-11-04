"""Ce qui peut quitter le PC quand le cerveau est un modele cloud.

Regle : la conversation courante part au cloud ; mails, finances, notes, agenda, fichiers,
memoire et projets restent sur le PC. Le tri se fait a chaque appel, dans le fournisseur :
aucun chemin (voix, satellite, iPhone) ne peut le contourner.

  - une demande sensible, ou un tour qui a appele un outil sensible, part au modele local ;
  - les tours sensibles deja passes sont retires de ce qu'on envoie au cloud ;
  - les passages de consigne marques local() n'y partent jamais.
"""
import re

from core.util import sans_accents

MODULES_SENSIBLES = frozenset({
    "agenda", "appel_direct", "appels", "budget", "colis", "deleguer_a_hermes", "discord_bot",
    "etude", "factures", "fichiers", "finances", "mail", "memoire", "notes", "projets",
    "rappels", "recherche", "reservation", "souvenirs", "taches", "time_tracker",
})
_MOTS_SENSIBLES = re.compile(
    r"\b(mails?|e ?mails?|courriels?|boite de reception|banque|compte bancaire|solde|salaires?|"
    r"impots?|factures?|depenses?|finances?|budget|mot de passe|code secret|medecin|ordonnance|"
    r"sante|rendez vous|mon agenda|mes notes|ma note|mes documents|mon document|mes fichiers|"
    r"mon fichier|mon cv|souviens|rappelle toi|rappelle moi|rappel|rappels|tu te rappelles|"
    r"ma memoire|sais de moi|sais sur moi)\b")
RELANCE_MOTS = 8                  # « et le deuxieme ? » : la suite d'un tour sensible reste locale

_VERDICTS = {}                     # phrase -> prive, selon l'aiguilleur

_LOCAL = re.compile(r"<<LOCAL>>(.*?)<</LOCAL>>", re.S)
_CLOUD = re.compile(r"<<CLOUD>>(.*?)<</CLOUD>>", re.S)


def local(texte):
    """Passage de consigne reserve au modele local."""
    return f"<<LOCAL>>{texte}<</LOCAL>>" if texte else ""


def cloud(texte):
    """Passage de consigne reserve au modele cloud."""
    return f"<<CLOUD>>{texte}<</CLOUD>>" if texte else ""


def pour_modele(systeme, vers_cloud):
    """La consigne telle que ce modele doit la lire, sans aucune balise."""
    garde, retire = (_CLOUD, _LOCAL) if vers_cloud else (_LOCAL, _CLOUD)
    return garde.sub(r"\1", retire.sub("", str(systeme or "")))


def _plat(texte):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", sans_accents(str(texte or "").lower())).split())


def marqueur_prive(question):
    """Bouclier avant tout envoi au cloud : la phrase contient un mot du domaine prive."""
    return bool(_MOTS_SENSIBLES.search(_plat(question)))


def noter_verdict(question, prive):
    """Retient ce que l'aiguilleur a compris de cette phrase (core/aiguilleur.py)."""
    while len(_VERDICTS) >= 200:
        del _VERDICTS[next(iter(_VERDICTS))]
    _VERDICTS[str(question or "").strip()] = bool(prive)


def question_sensible(question):
    """La phrase touche a un domaine prive : d'apres le sens si l'aiguilleur l'a lue, sinon
    par ses mots et les outils qu'elle appelle."""
    from core.routage_intentions import modules_pour_phrase
    verdict = _VERDICTS.get(str(question or "").strip())
    if verdict is not None:
        return verdict
    return marqueur_prive(question) or bool((modules_pour_phrase(question) or set()) & MODULES_SENSIBLES)


def outil_sensible(nom, arguments=None):
    """Le resultat de cet outil ne doit pas partir au cloud."""
    from core import registre
    reel = registre.resoudre_facade(nom, arguments or {})[0] or nom
    outil = registre.get(reel)
    return outil is not None and outil.module in MODULES_SENSIBLES


def _appels(message):
    contenu = message.get("content")
    if message.get("role") != "assistant" or isinstance(contenu, str):
        return []
    return [b for b in contenu or [] if getattr(b, "type", None) == "tool_use"]


def _tours(historique):
    """Decoupe l'historique en tours, chacun ouvert par une question de l'utilisateur."""
    tours = []
    for message in historique:
        if (message.get("role") == "user" and isinstance(message.get("content"), str)) or not tours:
            tours.append([])
        tours[-1].append(message)
    return tours


def _question(tour):
    return next((m["content"] for m in tour if isinstance(m.get("content"), str)), "")


def trier(historique):
    """Renvoie (rester_local, historique_pour_le_cloud)."""
    gardes, precedent_sensible, sensible = [], False, False
    for tour in _tours(historique):
        question = _question(tour)
        sensible = (question_sensible(question)
                    or any(outil_sensible(b.name, b.input) for m in tour for b in _appels(m))
                    or (precedent_sensible and len(question.split()) <= RELANCE_MOTS))
        if not sensible:
            gardes += tour
        precedent_sensible = sensible
    return sensible, gardes
