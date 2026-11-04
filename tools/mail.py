"""Lecture IMAP locale ; envoi et corbeille via l'API Gmail OAuth.

envoyer_mail et mettre_a_la_corbeille sont marques confirmation=True : le systeme
demande l'accord vocal de l'utilisateur avant d'agir.
"""
import base64
import datetime as dt
import email
import imaplib
import re
import smtplib
from contextlib import contextmanager
from email.header import decode_header, make_header
from email.message import EmailMessage
from email.utils import getaddresses, parseaddr

from core.api_erreurs import ReponseDirecte
from core.config import reglage
from core.journal import obtenir
from core.registre import outil
from core.util import sans_accents

LOG = obtenir()

MAIL_ADRESSE = reglage("mail.adresse", "")
MAIL_IMAP_SERVEUR = reglage("mail.serveur_imap", "imap.gmail.com")
IMAP_SERVEUR = MAIL_IMAP_SERVEUR
MAIL_IMAP_PORT = int(reglage("mail.port_imap", 993))
MAIL_IMAP_UTILISATEUR = reglage("mail.utilisateur_imap", "") or MAIL_ADRESSE
MAIL_MOT_DE_PASSE = (
    reglage("mail.mot_de_passe", "")
    or reglage("mail.mot_de_passe_app", "")
)
MAIL_IMAP_SSL = bool(reglage("mail.imap_ssl", True))


def _mail_mdp():
    """Mot de passe d'application (utilise aussi par tools/finances.py)."""
    return MAIL_MOT_DE_PASSE

# Brouillon en attente, rempli par preparer_mail puis envoye par envoyer_mail.
_BROUILLON = {}

# Identifiants des mails du dernier lire_mails, pour lire_mail / corbeille par numero.
_DERNIERS_MAILS = []
_DERNIERS_MESSAGE_IDS = []


def demande_envoi(phrase):
    """Vrai si l'utilisateur veut que le mail parte, pas seulement un brouillon."""
    mots = set(re.sub(r"[^a-z0-9]+", " ", sans_accents(str(phrase or "").lower())).split())
    return not mots & {"brouillon", "prepare", "preparer"} and bool(
        mots & {"envoie", "envoyer", "envoies", "envoyez", "transmets", "transmettre"})


def router_mail(phrase, piece=""):
    """Route les demandes naturelles de consultation et de synthèse des mails."""
    normalisee = " ".join(
        re.sub(r"[^a-z0-9]+", " ", sans_accents(str(phrase or "").lower())).split()
    )
    if any(negation in normalisee for negation in (
            "ne trie pas", "ne classe pas", "ne fais pas le tri",
            "ne lis pas", "ne liste pas", "ne veux pas", "n ai pas besoin")):
        return None

    mots = set(normalisee.split())
    # Ecrire un mail n'est pas consulter ses mails : « envoie un mail a X et dis-lui que... »
    # contient « dire » et « que », mais demande une redaction, confiee au modele.
    if "@" in str(phrase or "") or mots & {
            "envoie", "envoyer", "envoies", "envoi", "envoyez", "ecris", "ecrire", "ecrit",
            "redige", "rediger", "reponds", "repondre", "transmets", "transmettre"}:
        return None
    parle_de_mails = bool(mots & {
        "mail", "mails", "email", "emails", "courriel", "courriels",
        "messagerie", "boite",
    })
    if not parle_de_mails:
        return None

    demande_action = bool(mots & {
        "parle", "parler", "raconte", "raconter", "dis", "dire", "donne", "donner",
        "fais", "faire", "resume", "resumer", "recap", "recapitule", "recapituler",
        "bilan", "point", "consulte", "consulter", "regarde", "regarder", "lis",
        "lire", "liste", "lister", "affiche", "afficher", "montre", "montrer",
        "verifie", "verifier", "trie", "trier", "classe", "classer", "analyse",
        "analyser", "explique", "expliquer", "comprends", "comprendre",
        "voir", "regarder", "jeter", "jette", "oeil", "coup", "quoi", "quel", "quels",
        "quelles", "que",
    })
    if not demande_action:
        return None

    demande_recap = bool(mots & {
        "parle", "parler", "raconte", "raconter", "donne", "donner", "fais", "faire",
        "recap", "recapitule", "recapituler", "resume", "resumer", "bilan", "point",
        "important", "importants", "urgents", "urgence", "explique", "expliquer",
        "comprends", "comprendre", "que", "savoir", "contient", "contiennent",
        "recu", "recus", "voir", "jeter", "jette", "oeil", "coup",
    })
    jour_courant = bool(
        "aujourd hui" in normalisee
        or mots & {"aujourdhui", "auj"}
        or "du jour" in normalisee
    )
    if demande_recap and jour_courant:
        return "recap_mails_jour", {}
    if mots & {"trie", "trier", "tri", "classe", "classer", "classement", "analyse", "analyser"}:
        return "trier_mails", {}
    if demande_recap:
        return "trier_mails", {}
    if mots & {
        "lis", "lire", "liste", "lister", "affiche", "afficher", "montre",
        "montrer", "consulte", "consulter", "regarde", "regarder", "verifie",
        "verifier",
    }:
        return "lire_mails", {"nombre": 10}
    return None


_FOURNISSEURS = "gmail|googlemail|yahoo|hotmail|outlook|live|icloud|orange|free|sfr|laposte|wanadoo|proton|protonmail"
_ADRESSE_VALIDE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}", re.I)


def reparer_adresse(dictee):
    """Une adresse dictee : « arobase », « point », et le @ que Whisper perd souvent."""
    adresse = re.sub(r"\s+(?:arobase|arrobase|at)\s+", "@", f" {dictee} ".lower())
    adresse = re.sub(r"\s+point\s+", ".", adresse)
    adresse = "".join(adresse.split())
    if "@" not in adresse:
        adresse = re.sub(rf"(?<=[\w.])({_FOURNISSEURS})\.", r"@\1.", adresse, count=1)
    return adresse


def _mail_configure():
    return isinstance(MAIL_ADRESSE, str) and bool(MAIL_ADRESSE.strip())


def _api_messages(sans_interaction=False):
    from core.google_mail import service
    return service(
        MAIL_ADRESSE, sans_interaction=sans_interaction).users().messages()


@contextmanager
def _boite_imap():
    if not MAIL_IMAP_SERVEUR or not MAIL_IMAP_UTILISATEUR or not MAIL_MOT_DE_PASSE:
        raise RuntimeError(
            "La lecture IMAP n'est pas configurée. Renseigne mail.adresse, "
            "mail.mot_de_passe et mail.serveur_imap dans config.yaml."
        )
    connexion = None
    try:
        if MAIL_IMAP_SSL:
            connexion = imaplib.IMAP4_SSL(MAIL_IMAP_SERVEUR, MAIL_IMAP_PORT)
        else:
            connexion = imaplib.IMAP4(MAIL_IMAP_SERVEUR, MAIL_IMAP_PORT)
            connexion.starttls()
        connexion.login(MAIL_IMAP_UTILISATEUR, MAIL_MOT_DE_PASSE)
        statut, _ = connexion.select("INBOX", readonly=True)
        if statut != "OK":
            raise RuntimeError("Le serveur IMAP n'a pas permis d'ouvrir la boîte de réception.")
        yield connexion
    except imaplib.IMAP4.error:
        if "gmail" in str(MAIL_IMAP_SERVEUR).lower():
            raise RuntimeError(
                "Google a refusé la connexion IMAP. Le mot de passe habituel du "
                "compte ne fonctionne généralement pas : utilise un mot de passe "
                "d'application Google de 16 caractères, ou configure une "
                "authentification OAuth2."
            ) from None
        raise RuntimeError(
            "Le serveur IMAP a refusé l'authentification. Vérifie le serveur, "
            "le nom d'utilisateur et le mot de passe ; ce fournisseur peut "
            "exiger un mot de passe d'application ou OAuth2."
        ) from None
    finally:
        if connexion is not None:
            try:
                connexion.logout()
            except (imaplib.IMAP4.error, OSError):
                pass


def _uids_recents(connexion, nombre):
    statut, donnees = connexion.uid("search", None, "ALL")
    if statut != "OK":
        raise RuntimeError("Le serveur IMAP n'a pas pu lister les messages.")
    uids = (donnees[0] or b"").split()
    return uids[-nombre:][::-1]


def _uids_aujourdhui(connexion, nombre):
    date_imap = dt.date.today().strftime("%d-%b-%Y")
    statut, donnees = connexion.uid("search", None, "SINCE", date_imap)
    if statut != "OK":
        raise RuntimeError("Le serveur IMAP n'a pas pu rechercher les messages du jour.")
    uids = (donnees[0] or b"").split()
    return uids[-nombre:][::-1]


def _fetch_imap(connexion, uid, section="BODY.PEEK[]"):
    statut, donnees = connexion.uid("fetch", uid, f"({section})")
    if statut != "OK":
        raise RuntimeError("Le serveur IMAP n'a pas pu lire un message.")
    brut = next((element[1] for element in donnees or []
                 if isinstance(element, tuple) and len(element) > 1), b"")
    return email.message_from_bytes(brut)


def _memoriser_messages(uids, messages):
    _DERNIERS_MAILS[:] = uids
    _DERNIERS_MESSAGE_IDS[:] = [
        (message.get("Message-ID") or "").strip().strip("<>")
        for message in messages
    ]


def _decoder_entete(valeur):
    """Rend lisible un en-tete de mail encode (sujet, expediteur)."""
    if not valeur:
        return ""
    try:
        return str(make_header(decode_header(valeur)))
    except Exception:
        return valeur


def _corps_texte(message):
    """Extrait le texte brut d'un message, multipart ou non."""
    if message.is_multipart():
        for partie in message.walk():
            disposition = str(partie.get("Content-Disposition", ""))
            if partie.get_content_type() == "text/plain" and "attachment" not in disposition:
                charge = partie.get_payload(decode=True) or b""
                return charge.decode(partie.get_content_charset() or "utf-8", "replace")
        return ""
    charge = message.get_payload(decode=True) or b""
    return charge.decode(message.get_content_charset() or "utf-8", "replace")


@outil(
    nom="lire_mails",
    description="Liste les derniers mails recus (expediteur et objet) pour faire "
                "le tri. A utiliser pour 'lis mes mails', 'j'ai quoi comme mails', "
                "'fais le tri de ma boite'.",
    parametres={
        "type": "object",
        "properties": {
            "nombre": {"type": "integer",
                       "description": "Combien de mails lister (5 par defaut, max 10)."}
        },
    },
    lent=True,
    phrase_attente="D'accord, je regarde tes mails.",
)
def lire_mails(nombre: int = 5) -> str:
    """Liste les derniers mails recus (expediteur et objet) pour faire le tri."""
    if not _mail_configure():
        return "La messagerie n'est pas configuree."
    nombre = max(1, min(int(nombre), 10))
    try:
        with _boite_imap() as connexion:
            derniers = _uids_recents(connexion, nombre)
            messages = [
                _fetch_imap(connexion, uid, "BODY.PEEK[HEADER.FIELDS (FROM SUBJECT MESSAGE-ID)]")
                for uid in derniers
            ]
        _memoriser_messages(derniers, messages)
        lignes = []
        for i, message in enumerate(messages, 1):
            exp = _decoder_entete(message.get("From", ""))
            sujet = _decoder_entete(message.get("Subject", ""))
            nom, adresse = parseaddr(exp)
            lignes.append(f"{i}. De {nom or adresse or exp} : « {sujet or 'sans objet'} »")
        if not lignes:
            return "Ta boite de reception est vide."
        return "Tes derniers mails. " + " ".join(lignes)
    except Exception as e:
        return f"Impossible de lire les mails : {e}"


def _derniers_mails_avec_corps(nombre=10):
    """Lit les derniers mails sans modifier leur état de lecture."""
    nombre = max(1, min(int(nombre), 10))
    with _boite_imap() as connexion:
        derniers = _uids_recents(connexion, nombre)
        messages = [_fetch_imap(connexion, uid) for uid in derniers]
    _memoriser_messages(derniers, messages)
    resultats = []
    for numero, message in enumerate(messages, 1):
        expediteur = _decoder_entete(message.get("From", ""))
        nom, adresse = parseaddr(expediteur)
        resultats.append({
            "numero": numero,
            "expediteur": nom or adresse or expediteur,
            "adresse": adresse,
            "sujet": _decoder_entete(message.get("Subject", "")),
            "corps": _corps_texte(message).strip()[:3000],
        })
    return resultats


def _mails_recents_depuis_uids(connexion, uids):
    messages = [_fetch_imap(connexion, uid) for uid in uids]
    _memoriser_messages(uids, messages)
    resultats = []
    for numero, message in enumerate(messages, 1):
        expediteur = _decoder_entete(message.get("From", ""))
        nom, adresse = parseaddr(expediteur)
        resultats.append({
            "numero": numero,
            "expediteur": nom or adresse or expediteur,
            "adresse": adresse,
            "sujet": _decoder_entete(message.get("Subject", "")),
            "corps": _corps_texte(message).strip()[:3000],
        })
    return resultats


@outil(
    nom="recap_mails_jour",
    description="Résume les mails reçus aujourd'hui en les classant localement. "
                "Pour « fais-moi un récap de mes mails d'aujourd'hui » ou "
                "« résume les courriels du jour ». Lecture IMAP seule.",
    parametres={"type": "object", "properties": {}},
    lent=True,
    phrase_attente="Je regarde les mails reçus aujourd'hui.",
    final=True,
)
def recap_mails_jour() -> str:
    """Classe localement les dix derniers courriels reçus aujourd'hui."""
    if not _mail_configure():
        return "La messagerie n'est pas configurée."
    try:
        with _boite_imap() as connexion:
            uids = _uids_aujourdhui(connexion, 10)
            mails = _mails_recents_depuis_uids(connexion, uids)
        if not mails:
            return "Tu n'as reçu aucun mail aujourd'hui."
        from core.mail_triage import classer, formater
        return formater(mails, classer(mails))
    except Exception as erreur:
        return f"Impossible de résumer les mails d'aujourd'hui : {erreur}"


def mails_associes(adresses, nombre=3):
    """Lit quelques échanges récents liés aux adresses d'une réunion, en lecture seule."""
    participants = {str(adresse).strip().lower() for adresse in adresses
                    if "@" in str(adresse)}
    if not participants or not _mail_configure():
        return []
    trouves = []
    with _boite_imap() as connexion:
        for uid in _uids_recents(connexion, 100):
            entetes = _fetch_imap(
                connexion, uid,
                "BODY.PEEK[HEADER.FIELDS (FROM TO CC SUBJECT MESSAGE-ID)]",
            )
            adresses_mail = {
                adresse.lower() for _, adresse in getaddresses(
                    entetes.get_all("From", []) + entetes.get_all("To", [])
                    + entetes.get_all("Cc", []))
                if adresse and "@" in adresse
            }
            if not participants.intersection(adresses_mail):
                continue
            detail = _fetch_imap(connexion, uid)
            exp = _decoder_entete(detail.get("From", ""))
            nom, adresse = parseaddr(exp)
            trouves.append({
                "expediteur": nom or adresse or exp,
                "sujet": _decoder_entete(detail.get("Subject", "")),
                "corps": _corps_texte(detail).strip()[:2500],
            })
            if len(trouves) >= max(1, min(int(nombre), 5)):
                break
    return trouves


@outil(
    nom="trier_mails",
    description="Classe les 10 derniers mails par urgence, client mécontent et newsletter "
                "avec Ollama local. Pour 'fais le tri de mes mails' ou 'quels mails sont "
                "importants'. Les contenus restent sur cet ordinateur.",
    parametres={"type": "object", "properties": {}},
    lent=True,
    phrase_attente="Je classe tes dix derniers mails avec le modèle local.",
)
def trier_mails() -> str:
    """Classe localement les dix derniers courriels, en lecture seule."""
    if not _mail_configure():
        return "La messagerie n'est pas configurée."
    try:
        from core.mail_triage import classer, formater
        mails = _derniers_mails_avec_corps(10)
        if not mails:
            return "Ta boîte de réception est vide."
        return formater(mails, classer(mails))
    except Exception as erreur:
        return f"Impossible de trier les mails : {erreur}"


@outil(
    nom="lire_mail",
    description="Lit en detail le contenu d'un mail de la derniere liste, par son "
                "numero. A utiliser avant de repondre a un mail, pour en connaitre "
                "le contenu et l'adresse de l'expediteur.",
    parametres={
        "type": "object",
        "properties": {
            "numero": {"type": "integer",
                       "description": "Numero du mail dans la liste (1 = le plus recent)."}
        },
        "required": ["numero"],
    },
    lent=True,
    phrase_attente="D'accord, je regarde tes mails.",
)
def lire_mail(numero: int = 1) -> str:
    """Lit en detail un mail de la derniere liste, par son numero."""
    if not _mail_configure():
        return "La messagerie n'est pas configuree."
    if not _DERNIERS_MAILS:
        return "Demande-moi d'abord de lister tes mails."
    numero = int(numero)
    if numero < 1 or numero > len(_DERNIERS_MAILS):
        return f"Je n'ai pas de mail numero {numero}."
    try:
        with _boite_imap() as connexion:
            message = _fetch_imap(connexion, _DERNIERS_MAILS[numero - 1])
        exp = _decoder_entete(message.get("From", ""))
        sujet = _decoder_entete(message.get("Subject", ""))
        nom, adresse = parseaddr(exp)
        corps = _corps_texte(message).strip()
        if len(corps) > 1200:
            corps = corps[:1200] + "..."
        return (f"Mail de {nom or adresse} ({adresse}), objet « {sujet} ». "
                f"Contenu : {corps}")
    except Exception as e:
        return f"Impossible de lire ce mail : {e}"


@outil(
    nom="preparer_mail",
    description="Premiere etape pour ecrire ou envoyer un mail : prepare le brouillon "
                "(destinataire, objet court de quelques mots qui resume le sujet, message "
                "redige a la premiere personne, sans le nom du destinataire comme signature). Si "
                "l'utilisateur demande d'envoyer, appelle ensuite envoyer_mail : le systeme "
                "lui demandera de confirmer. Pour une reponse, mets l'adresse de "
                "l'expediteur en destinataire et 'Re: ' devant l'objet.",
    parametres={
        "type": "object",
        "properties": {
            "destinataire": {"type": "string", "description": "Adresse email du destinataire."},
            "sujet": {"type": "string", "description": "Objet du mail."},
            "corps": {"type": "string", "description": "Texte du message."},
        },
        "required": ["destinataire", "sujet", "corps"],
    },
)
def preparer_mail(destinataire: str, sujet: str, corps: str) -> str:
    """Prepare un brouillon de mail SANS l'envoyer, et le lit pour validation."""
    if not _mail_configure():
        return "La messagerie n'est pas configuree."
    destinataire = reparer_adresse(destinataire)
    if not _ADRESSE_VALIDE.fullmatch(destinataire):
        # Dit tel quel : sinon le modele part chercher l'adresse sur le web.
        return ReponseDirecte(f"L'adresse « {destinataire} » n'est pas valide, je n'ai rien préparé. "
                              "Redis-la en disant bien « arobase » et « point », ou écris-la.")
    _BROUILLON.clear()
    _BROUILLON.update({
        "destinataire": destinataire,
        "sujet": sujet.strip(),
        "corps": corps.strip(),
    })
    return (f"Brouillon pret pour {destinataire}, objet « {sujet} ». "
            f"Le message dit : {corps}.")


@outil(
    nom="preparer_reponse_mail",
    description="Prépare un brouillon de réponse à un mail récent sans l'envoyer. "
                "Utilise le numéro de la liste de mails et le texte de réponse rédigé "
                "pour l'utilisateur. Envoi séparé avec confirmation explicite.",
    parametres={
        "type": "object",
        "properties": {
            "numero": {"type": "integer", "description": "Numéro du mail récent."},
            "corps": {"type": "string", "description": "Texte du brouillon de réponse."},
        },
        "required": ["numero", "corps"],
    },
)
def preparer_reponse_mail(numero: int, corps: str) -> str:
    """Prépare une réponse au mail choisi, sans envoi."""
    if not _mail_configure():
        return "La messagerie n'est pas configurée."
    if not _DERNIERS_MAILS:
        return "Demande-moi d'abord de lister ou trier tes mails."
    numero = int(numero)
    if numero < 1 or numero > len(_DERNIERS_MAILS):
        return f"Je n'ai pas de mail numéro {numero}."
    try:
        with _boite_imap() as connexion:
            message = _fetch_imap(
                connexion, _DERNIERS_MAILS[numero - 1],
                "BODY.PEEK[HEADER.FIELDS (FROM SUBJECT)]",
            )
        expediteur = _decoder_entete(message.get("From", ""))
        _, adresse = parseaddr(expediteur)
        if not adresse or "@" not in adresse:
            return "Je ne trouve pas d'adresse de réponse fiable dans ce mail."
        sujet = _decoder_entete(message.get("Subject", "")).strip()
        sujet = sujet if sujet.lower().startswith("re:") else f"Re: {sujet}"
        return preparer_mail(adresse, sujet, corps)
    except Exception as erreur:
        return f"Impossible de préparer la réponse : {erreur}"


def _expedier(msg):
    """Gmail OAuth s'il est autorise, sinon le mot de passe d'application de la lecture.
    On ne bascule que si l'acces manque : un envoi deja tente n'est jamais rejoue."""
    try:
        messages = _api_messages(sans_interaction=True)
    except Exception:
        if not MAIL_MOT_DE_PASSE:
            raise
        _expedier_smtp(msg)
        return
    brut = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii").rstrip("=")
    messages.send(userId="me", body={"raw": brut}).execute()


def _expedier_smtp(msg):
    serveur = reglage("mail.serveur_smtp", "smtp.gmail.com")
    with smtplib.SMTP_SSL(serveur, int(reglage("mail.port_smtp", 465)), timeout=20) as smtp:
        smtp.login(MAIL_IMAP_UTILISATEUR, MAIL_MOT_DE_PASSE)
        smtp.send_message(msg)


def _annonce_envoi(args):
    # On dit ce qui part vraiment : destinataire, objet et debut du message.
    dest = _BROUILLON.get("destinataire") or "le destinataire"
    sujet = " ".join(str(_BROUILLON.get("sujet", "")).split())[:100]
    corps = " ".join(str(_BROUILLON.get("corps", "")).split())
    debut = corps[:160] + ("…" if len(corps) > 160 else "")
    return (f"Je vais envoyer le mail a {dest}"
            + (f", objet : {sujet}" if sujet else "")
            + (f". Il commence par : {debut}" if debut else "") + ".")


@outil(
    nom="envoyer_mail",
    description="Envoie le brouillon prepare. A appeler quand l'utilisateur veut "
                "envoyer le mail : le systeme lui demandera de confirmer avant.",
    confirmation=True,
    annonce=_annonce_envoi,
)
def envoyer_mail() -> str:
    """Envoie le brouillon prepare. La confirmation est geree par le systeme."""
    if not _BROUILLON:
        return "Aucun brouillon a envoyer. Prepare d'abord un message."
    try:
        msg = EmailMessage()
        msg["From"] = MAIL_ADRESSE
        msg["To"] = _BROUILLON["destinataire"]
        msg["Subject"] = _BROUILLON["sujet"]
        msg.set_content(_BROUILLON["corps"])
        _expedier(msg)
        destinataire = _BROUILLON["destinataire"]
        _BROUILLON.clear()
        return f"Mail envoye a {destinataire}."
    except Exception as e:
        LOG.warning("envoi du mail : %s", type(e).__name__)
        return ReponseDirecte("Échec de l'envoi : le serveur de mail n'a pas accepté le message. "
                              "Ton brouillon est gardé, tu peux réessayer dans un moment.")


def _annonce_corbeille(args):
    return f"Je vais mettre le mail numero {args.get('numero', 1)} a la corbeille."


@outil(
    nom="mettre_a_la_corbeille",
    description="Deplace un mail de la derniere liste vers la corbeille (recuperable "
                "30 jours) quand l'utilisateur dit 'supprime' ou 'jette' un mail. Ne "
                "supprime jamais definitivement.",
    parametres={
        "type": "object",
        "properties": {
            "numero": {"type": "integer",
                       "description": "Numero du mail dans la liste (1 = le plus recent)."}
        },
        "required": ["numero"],
    },
    confirmation=True,
    annonce=_annonce_corbeille,
)
def mettre_a_la_corbeille(numero: int = 1) -> str:
    """Deplace un mail vers la corbeille Gmail (recuperable 30 jours)."""
    if not _mail_configure():
        return "La messagerie n'est pas configuree."
    if not _DERNIERS_MAILS:
        return "Demande-moi d'abord de lister tes mails."
    numero = int(numero)
    if numero < 1 or numero > len(_DERNIERS_MAILS):
        return f"Je n'ai pas de mail numero {numero}."
    if numero > len(_DERNIERS_MESSAGE_IDS) or not _DERNIERS_MESSAGE_IDS[numero - 1]:
        return "Je ne peux pas identifier ce mail pour la corbeille : son en-tête Message-ID est absent."
    if "gmail" not in str(MAIL_IMAP_SERVEUR).lower():
        return "La lecture IMAP fonctionne pour ce fournisseur, mais la corbeille reste disponible uniquement pour Gmail OAuth."
    try:
        message_id = _DERNIERS_MESSAGE_IDS[numero - 1]
        resultat = _api_messages().list(
            userId="me", q=f"rfc822msgid:{message_id}", maxResults=2
        ).execute()
        correspondances = resultat.get("messages", [])
        if len(correspondances) != 1:
            return "Je n'ai pas trouvé un message Gmail unique correspondant ; rien n'a été déplacé."
        _api_messages().trash(
            userId="me", id=correspondances[0]["id"]).execute()
        return "Mail mis a la corbeille, recuperable pendant trente jours."
    except Exception as e:
        return f"Impossible de mettre a la corbeille : {e}"
