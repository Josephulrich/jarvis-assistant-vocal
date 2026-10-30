"""Qui est Jarvis, et qui l'a cree.

Les petits modeles locaux repondent parfois « je suis une IA creee par Microsoft » (ou
OpenAI, Alibaba...). Les questions d'identite sont donc routees SANS le LLM vers une reponse
fixe : Jarvis, l'assistant personnel de son createur (config assistant.createur, sinon
assistant.prenom_utilisateur). La consigne systeme dit la meme chose (core/personnalite).
"""
import re

from core import config
from core.registre import outil
from core.util import sans_accents

_VERBES = (r"(?:cree|creee|concu|concue|fait|faite|fabrique|fabriquee|programme|programmee|code|codee|"
           r"developpe|developpee|construit|construite|assemble|assemblee|invente|inventee|entraine|entrainee)")
_QUESTIONS = (
    rf"\bqui (?:t a|t as|vous a|l a) {_VERBES}\b",
    rf"\b(?:tu as|t as|tu es|t es|as tu|es tu) (?:ete )?{_VERBES} par qui\b",
    rf"\bpar qui (?:as tu|es tu|tu as|tu es|t as|t es) (?:ete )?{_VERBES}\b",
    r"\b(?:qui est|c est qui|quel est) ton (?:createur|createurs|concepteur|developpeur|inventeur|papa|pere)\b",
    r"\bton (?:createur|concepteur|developpeur) c est qui\b",
    r"^(?:mais )?(?:qui es tu|qui est tu|tu es qui|t es qui|qui etes vous|tu es quoi|t es quoi)"
    r"(?: (?:exactement|vraiment|au juste|en fait))?$",
    r"\b(?:quelle entreprise|quelle societe|quelle boite) (?:t a|ta|t as) {v}\b".format(v=_VERBES),
    r"^(?:presente toi|presentes toi)\b",
    r"\b(?:es tu|tu es|t es) (?:chatgpt|chat gpt|copilot|cortana|qwen|claude|gemini|une ia de (?:microsoft|openai|alibaba|google|meta))\b",
)


def _plat(phrase):
    texte = re.sub(r"^\s*(hey\s+)?jarvis[\s,:]*", "", str(phrase or ""), flags=re.I)
    return " ".join(re.sub(r"[^a-z0-9]+", " ", sans_accents(texte.lower())).split())


def est_question_identite(phrase):
    texte = _plat(phrase)
    return bool(texte) and any(re.search(motif, texte) for motif in _QUESTIONS)


def router_identite(phrase, piece=""):
    return ("presenter_jarvis", {}) if est_question_identite(phrase) else None


def reponse_identite(createur="", prenom=""):
    createur, prenom = str(createur or "").strip(), str(prenom or "").strip()
    createur = createur or prenom
    if createur and (not prenom or createur == prenom):
        return (f"Je suis Jarvis, ton assistant personnel. C'est toi, {createur}, qui m'as créé "
                "et assemblé ; aucune entreprise, ni Microsoft, ni OpenAI, ni Alibaba.")
    if createur:
        return (f"Je suis Jarvis, l'assistant personnel créé et assemblé par {createur}. "
                "Aucune entreprise ne m'a créé, ni Microsoft, ni OpenAI, ni Alibaba.")
    return ("Je suis Jarvis, ton assistant personnel. C'est toi qui m'as créé et assemblé ; "
            "aucune entreprise, ni Microsoft, ni OpenAI, ni Alibaba.")


@outil(
    nom="presenter_jarvis",
    description="Dit qui est Jarvis et qui l'a cree. Pour 'qui t'a cree', 'qui es-tu', "
                "'qui est ton createur', 'tu as ete cree par qui', 'es-tu ChatGPT'.",
    mcp_expose=False,
    final=True,
)
def presenter_jarvis() -> str:
    return reponse_identite(config.reglage("assistant.createur", ""),
                            config.reglage("assistant.prenom_utilisateur", ""))
