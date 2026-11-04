"""Rappels, pour « rappelle-moi d'appeler le medecin demain a 18 h » ou « tous les soirs »."""
import datetime as dt

from core import rappels
from core.registre import outil


@outil(
    nom="creer_rappel",
    description="Programme un rappel, unique ou repete : Jarvis le dira a ce moment-la, meme "
                "apres un redemarrage. Pour 'rappelle-moi de...', 'previens-moi demain a...', "
                "'tous les jours a...'. Sans heure citee, laisse quand vide : Jarvis choisit le moment.",
    parametres={
        "type": "object",
        "properties": {
            "quand": {"type": "string",
                      "description": "Date et heure ISO locales, ex. 2026-11-05T18:00:00. "
                                     "Vide si l'utilisateur n'a pas donne de moment."},
            "texte": {"type": "string", "description": "Ce qu'il faudra rappeler, ex. appeler le medecin."},
            "jour": {"type": "string", "description": "Jour de la semaine cite par l'utilisateur "
                                                      "(lundi, mardi...), sinon vide."},
            "repetition": {"type": "string",
                           "description": "Vide pour un rappel unique. 'quotidien' ; 'semaine:0,3' pour "
                                          "lundi et jeudi (0 = lundi) ; 'minutes:120' pour toutes les 2 heures."},
        },
        "required": ["texte"],
    },
    final=True,
)
def creer_rappel(quand: str = "", texte: str = "", jour: str = "", repetition: str = "") -> str:
    if not str(texte or "").strip():
        return "Que dois-je te rappeler ?"
    maintenant = dt.datetime.now().astimezone()
    repetition = rappels.normaliser_repetition(repetition)
    choisi = False
    if str(quand or "").strip():
        try:
            moment = rappels.sur_le_jour(rappels.lire_date(quand), jour)
        except ValueError:
            return f"Je n'ai pas compris la date « {quand} » : donne-la au format ISO."
    elif repetition.startswith("minutes:"):
        moment = rappels.suivant(maintenant, repetition, maintenant)
    else:
        moment, choisi = rappels.creneau(maintenant), not repetition
    if repetition and not repetition.startswith("minutes:"):
        moment = rappels.suivant(moment, repetition, maintenant)
    if moment <= maintenant:
        return f"Cette date est déjà passée ({rappels.en_clair(moment)})."
    rappels.ajouter(moment, texte, repetition)
    fin = " Si une autre heure t'arrange mieux, dis-le-moi." if choisi else ""
    return rappels.confirmation(texte, moment, maintenant, repetition) + fin


@outil(
    nom="mes_rappels",
    description="Liste les rappels programmes. Pour 'quels sont mes rappels ?'.",
    final=True,
)
def mes_rappels() -> str:
    prevus = rappels.a_venir()
    if not prevus:
        return "Tu n'as aucun rappel pour l'instant."

    def moment(rappel):
        if rappel["repetition"]:
            return rappels.repetition_en_clair(rappel["quand"], rappel["repetition"])
        return rappels.en_clair(rappel["quand"])

    return "Tes rappels : " + " ; ".join(f"{moment(r)}, {r['texte']}" for r in prevus[:10]) + "."


@outil(
    nom="annuler_rappel",
    description="Annule un rappel d'apres son contenu, repete ou non. Pour 'annule le rappel du "
                "medecin', 'arrete de me rappeler de boire'.",
    parametres={
        "type": "object",
        "properties": {"texte": {"type": "string", "description": "Un mot du rappel a annuler."}},
        "required": ["texte"],
    },
    final=True,
)
def annuler_rappel(texte: str) -> str:
    nombre = rappels.annuler(texte)
    if not nombre:
        return "Je ne trouve pas ce rappel."
    return "C'est annulé, je ne t'en parle plus." if nombre == 1 else f"J'en ai annulé {nombre}, je ne t'en parle plus."
