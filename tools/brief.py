"""Brief : heure + meteo + apercu des derniers mails, en un seul outil."""
import re

from core.registre import outil
from core.util import sans_accents
from core import modules
from core.config import reglage
from tools.mail import _mail_configure, lire_mails, trier_mails
from tools.meteo import meteo
from tools.temps import heure_et_date


def _mails_du_brief() -> str:
    if not _mail_configure():
        return ""
    if bool(reglage("mail.triage_demarrage", False)):
        return trier_mails()
    return lire_mails(5)


@outil(
    nom="bilan_journee",
    description="Fait le bilan de la journee : rendez-vous de demain et taches restantes. Pour "
                "'fais-moi le bilan de ma journee', 'le point sur ma journee'.",
    final=True,
)
def bilan_journee() -> str:
    from core import proactivite
    return proactivite.bilan_journee()


def router_bilan(phrase, piece=""):
    """Prioritaire : « bilan » seul pourrait partir vers le diagnostic ou les mails."""
    if piece:
        return None
    texte = " ".join(re.sub(r"[^a-z0-9]+", " ", sans_accents(str(phrase or "").lower())).split())
    if re.search(r"\b(bilan|point|recap\w*|resume)( de| du| sur)?( ma| la| cette)? journee\b", texte):
        return "bilan_journee", {}
    return None


@outil(
    nom="faire_brief",
    description="Fait un brief : l'heure, la meteo, les colis attendus et un apercu des derniers mails. "
                "A utiliser quand l'utilisateur dit 'fais-moi un brief', 'quoi de "
                "neuf', 'ma journee'. Apres le brief, propose de lire, repondre ou "
                "jeter un mail.",
    lent=True,
    phrase_attente="D'accord, je te prepare ton brief, un instant.",
)
def faire_brief() -> str:
    """Brief du moment : heure, meteo, deadlines Loopstr et apercu des nouveaux mails."""
    morceaux = [heure_et_date(), meteo()]
    contenu, admin = modules.actif("loopstr"), modules.actif("colis")
    try:
        if not contenu:
            raise LookupError("module contenu desactive")
        from tools.loopstr import deadlines_brief
        deadlines = deadlines_brief()
        if deadlines:
            morceaux.append(deadlines)
    except Exception:
        pass
    try:
        if not admin:
            raise LookupError("module admin desactive")
        from tools.colis import colis_du_brief
        colis = colis_du_brief()
        if colis:
            morceaux.append(colis)
    except Exception:
        pass
    try:
        if not contenu:
            raise LookupError("module contenu desactive")
        from tools.suivi import contenus_du_brief
        retard = contenus_du_brief()
        if retard:
            morceaux.append(retard)
    except Exception:
        pass
    mails = _mails_du_brief()
    if mails:
        morceaux.append(mails)
    return " ".join(morceaux)
