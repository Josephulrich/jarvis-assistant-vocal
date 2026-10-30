"""Brief : heure + meteo + apercu des derniers mails, en un seul outil."""
from core.registre import outil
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
