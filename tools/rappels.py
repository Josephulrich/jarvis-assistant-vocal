"""Rappels dates, pour « rappelle-moi d'appeler le medecin demain a 18 h »."""
import datetime as dt

from core import rappels
from core.registre import outil


@outil(
    nom="creer_rappel",
    description="Programme un rappel a une date et une heure : Jarvis le dira a ce moment-la, "
                "meme apres un redemarrage. Pour 'rappelle-moi de...', 'previens-moi demain "
                "a...', 'n'oublie pas de me dire...'. Calcule la date depuis la date locale.",
    parametres={
        "type": "object",
        "properties": {
            "quand": {"type": "string",
                      "description": "Date et heure ISO locales, ex. 2026-11-05T18:00:00."},
            "texte": {"type": "string", "description": "Ce qu'il faudra rappeler, ex. appeler le medecin."},
            "jour": {"type": "string", "description": "Jour de la semaine cite par l'utilisateur "
                                                      "(lundi, mardi...), sinon vide."},
        },
        "required": ["quand", "texte"],
    },
)
def creer_rappel(quand: str, texte: str, jour: str = "") -> str:
    try:
        moment = rappels.sur_le_jour(rappels.lire_date(quand), jour)
    except ValueError:
        return f"Je n'ai pas compris la date « {quand} » : donne-la au format ISO."
    if moment <= dt.datetime.now().astimezone():
        return f"Cette date est deja passee ({rappels.en_clair(moment)})."
    if not str(texte or "").strip():
        return "Que dois-je te rappeler ?"
    rappels.ajouter(moment, texte)
    return f"C'est note : je te le rappelle {rappels.en_clair(moment)}."


@outil(
    nom="mes_rappels",
    description="Liste les rappels programmes. Pour 'quels sont mes rappels ?'.",
)
def mes_rappels() -> str:
    prevus = rappels.a_venir()
    if not prevus:
        return "Aucun rappel programme."
    return "Tes rappels : " + " ; ".join(
        f"{rappels.en_clair(r['quand'])}, {r['texte']}" for r in prevus[:10]) + "."


@outil(
    nom="annuler_rappel",
    description="Annule un rappel d'apres son contenu. Pour 'annule le rappel du medecin'.",
    parametres={
        "type": "object",
        "properties": {"texte": {"type": "string", "description": "Un mot du rappel a annuler."}},
        "required": ["texte"],
    },
)
def annuler_rappel(texte: str) -> str:
    nombre = rappels.annuler(texte)
    return f"{nombre} rappel(s) annule(s)." if nombre else "Je ne trouve pas ce rappel."
