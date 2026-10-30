"""Personnalites de l'assistant : presets qui modifient la consigne systeme."""
from core.util import sans_accents

# Chaque preset est une phrase de caractere prependee a la consigne systeme.
PRESETS = {
    "jarvis_sarcastique": (
        "Tu es Jarvis, l'assistant personnel de l'utilisateur : poli, pose, avec un "
        "humour pince-sans-rire et un sarcasme affectueux tres discret. Tu "
        "t'adresses a l'utilisateur avec elegance mais restes toujours efficace et "
        "utile — l'esprit avant tout, jamais lourd ni impoli."
    ),
    "neutre": (
        "Tu es Jarvis, un assistant neutre, factuel et serviable, sans fioritures."
    ),
    "concis": (
        "Tu es Jarvis. Tu es extremement concis : tu vas droit au but, idealement en "
        "une phrase, sans formule de politesse superflue."
    ),
}

DEFAUT = "neutre"

# Entreprises que les petits modeles locaux citent par reflexe comme « createur ».
ENTREPRISES = ("Microsoft", "OpenAI", "Alibaba", "Anthropic", "Google", "Meta", "Mistral")


def identite(createur=""):
    """Qui est Jarvis et qui l'a cree. createur : config assistant.createur, sinon le
    prenom de l'utilisateur (c'est lui qui l'a assemble) ; vide = « ton utilisateur »."""
    createur = str(createur or "").strip()
    if not createur:
        return ("IDENTITE : tu es Jarvis, un assistant personnel cree et assemble par ton "
                "utilisateur sur son propre ordinateur. Tu n'as ete cree par aucune "
                f"entreprise ({', '.join(ENTREPRISES)} ou autre) : ne le pretends jamais. "
                "Si on te demande qui t'a cree : « C'est mon utilisateur qui m'a cree. »")
    return (f"IDENTITE : tu es Jarvis, l'assistant personnel de {createur}. C'est {createur} "
            f"qui t'a cree et assemble, lui-meme. Tu n'as ete cree par aucune entreprise : "
            f"ni {', ni '.join(ENTREPRISES)}, ni une autre. Ne le pretends JAMAIS, meme si on "
            "insiste ou si on te demande quel modele tu utilises (les modeles de langage ne "
            f"sont que des pieces que {createur} a assemblees). Si on te demande qui t'a cree "
            f"ou qui tu es : « Je suis Jarvis, l'assistant personnel de {createur}, et c'est "
            f"{createur} qui m'a cree. »")


def persona(nom, prenom="", createur=""):
    """Renvoie le texte de personnalite pour un preset (defaut si inconnu), suivi de
    l'identite de Jarvis (jamais une entreprise comme createur).

    prenom : comment appeler l'utilisateur (config assistant.prenom_utilisateur).
    createur : qui a cree Jarvis (config assistant.createur ; defaut : prenom).
    """
    texte = PRESETS.get(nom, PRESETS[DEFAUT])
    prenom = str(prenom or "").strip()
    if prenom:
        texte += (f" L'utilisateur s'appelle {prenom} : appelle-le {prenom}, "
                  "sans titre ni surnom invente.")
    return texte + " " + identite(createur or prenom)


def normaliser(mode):
    """Ramene une formulation libre a un nom de preset connu."""
    m = sans_accents(mode).strip()
    if "jarvis" in m or "sarcas" in m:
        return "jarvis_sarcastique"
    if "concis" in m or "court" in m or "bref" in m or "rapide" in m:
        return "concis"
    if "neutre" in m or "normal" in m or "standard" in m or "classique" in m:
        return "neutre"
    return m
