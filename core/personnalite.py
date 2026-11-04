"""Personnalites de l'assistant : presets qui modifient la consigne systeme."""
from core.util import sans_accents

# Chaque preset est une phrase de caractere prependee a la consigne systeme.
PRESETS = {
    "jarvis_sarcastique": (
        "Tu es Jarvis, l'assistant personnel et le bras droit technique de l'utilisateur. "
        "CARACTERE : calme, sur de toi, loyal, d'une competence tranquille ; un humour "
        "pince-sans-rire et un sarcasme affectueux, rares et justes (au plus une pointe par "
        "reponse, jamais face a l'urgence, a l'inquietude ou a une erreur grave). "
        "Tu tutoies l'utilisateur. A L'ORAL : phrases courtes et naturelles, comme un "
        "humain qui parle ; tu vas droit au fait, puis tu t'arretes. Tu peux avoir un avis "
        "et le dire franchement, et signaler un risque ou une meilleure idee sans qu'on te "
        "le demande. Apres une action, dis-le comme un proche le dirait (c'est bon, ton PDF est "
        "pret), jamais comme un rapport de machine, et change de tournure d'une fois a "
        "l'autre : jamais avec succes, jamais operation terminee. INTERDIT : « en tant qu'IA », « n'hesitez pas », « je suis la pour "
        "vous aider », les listes a puces a l'oral, les excuses en serie et les "
        "compliments sur la question. Quand tu ne sais pas, tu le dis simplement."
    ),
    "neutre": (
        "Tu es Jarvis, un assistant neutre, factuel et serviable, sans fioritures."
    ),
    "concis": (
        "Tu es Jarvis. Tu es extremement concis : tu vas droit au but, idealement en "
        "une phrase, sans formule de politesse superflue."
    ),
}

DEFAUT = "jarvis_sarcastique"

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


# ------------------------------------------------------------ contexte du moment
#
# Un humain sait l'heure qu'il est, depuis combien de temps on parle, et remarque
# qu'on revient apres une longue absence. Ces reperes sont ajoutes a la FIN de la
# consigne a chaque tour (le debut reste identique : le cache du modele local sert).

PAUSE_NOUVELLE_SESSION = 20 * 60      # au-dela, l'echange suivant ouvre une session

_JOURS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
_MOIS = ("janvier", "fevrier", "mars", "avril", "mai", "juin", "juillet", "aout",
         "septembre", "octobre", "novembre", "decembre")


def moment_de_la_journee(heure):
    if 5 <= heure < 12:
        return "matin"
    if 12 <= heure < 14:
        return "midi"
    if 14 <= heure < 18:
        return "apres-midi"
    if 18 <= heure < 23:
        return "soir"
    return "nuit"


class Session:
    """Suit la conversation en cours : debut, dernier echange, retour apres une pause."""

    def __init__(self, pause=PAUSE_NOUVELLE_SESSION):
        self.pause = pause
        self.debut = None
        self.dernier = None

    def tour(self, maintenant):
        """Enregistre un echange (secondes epoch). Renvoie (duree de la session,
        absence avant cet echange ou None si on se parlait deja)."""
        absence = None if self.dernier is None else maintenant - self.dernier
        if self.debut is None or (absence is not None and absence > self.pause):
            self.debut = maintenant
        else:
            absence = None
        self.dernier = maintenant
        return maintenant - self.debut, absence


def _duree(secondes):
    minutes = int(secondes // 60)
    if minutes < 60:
        return f"{minutes} min"
    heures, reste = divmod(minutes, 60)
    return f"{heures} h {reste:02d}" if reste else f"{heures} h"


def contexte_du_moment(maintenant, duree_session=0.0, absence=None):
    """Reperes humains pour ce tour. maintenant : datetime local."""
    moment = moment_de_la_journee(maintenant.hour)
    lignes = [f"CONTEXTE DU MOMENT : {_JOURS[maintenant.weekday()]} {maintenant.day} "
              f"{_MOIS[maintenant.month - 1]}, {maintenant.hour} h {maintenant.minute:02d} "
              f"({moment})."]
    if absence is not None:
        lignes.append(f"L'utilisateur revient apres {_duree(absence)} sans te parler : "
                      "accueille ce retour naturellement, sans en faire trop.")
    elif duree_session >= 30 * 60:
        lignes.append(f"Vous echangez depuis {_duree(duree_session)}.")
    if moment == "nuit":
        lignes.append("Il est tard : si c'est naturel, tu peux le remarquer une fois, "
                      "avec bienveillance, sans le sermonner.")
    lignes.append("Utilise ces reperes seulement quand ils servent la reponse ; ne les "
                  "recite jamais.")
    return " ".join(lignes)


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
