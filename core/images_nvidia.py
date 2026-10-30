"""Generation d'images par l'API NVIDIA hebergee (build.nvidia.com), modele FLUX.1-dev.

Fonction CLOUD assumee : la description part sur le reseau vers ai.api.nvidia.com.

    generer("un robot humanoide") -> Path de l'image enregistree dans output/images/
                                     (leve ErreurImage avec la cause reelle sinon)
    etat_cle()                    -> (niveau, message) sur l'expiration de la cle

Cle : FLUX1_API_KEY, date d'expiration : FLUX1_KEY_EXPIRY (AAAA-MM-JJ), lues dans .env
(core/env_local.py), jamais en dur ni dans les journaux. Modele et reglages :
section images de config.yaml (images.modele = "black-forest-labs/flux.1-dev").

API (exemple officiel de build.nvidia.com) :
    POST https://ai.api.nvidia.com/v1/genai/<modele>
    {"prompt", "mode": "base", "cfg_scale", "width", "height", "seed", "steps"}
 -> {"artifacts": [{"base64", "finishReason": SUCCESS | ERROR | CONTENT_FILTERED, "seed"}]}
"""
import base64
import logging
import re
from datetime import date, datetime
from pathlib import Path

from core import env_local
from core.config import reglage
from core.util import sans_accents

LOG = logging.getLogger("jarvis.images")

RACINE = Path(__file__).resolve().parent.parent
URL_BASE = "https://ai.api.nvidia.com/v1/genai/"
MODELE_DEFAUT = "black-forest-labs/flux.1-dev"
# Secours si le modele principal est en panne chez NVIDIA (5xx ou pas de reponse) :
# meme famille, 4 etapes, bien plus rapide.
MODELE_SECOURS = "black-forest-labs/flux.1-schnell"
VAR_CLE, VAR_EXPIRATION = "FLUX1_API_KEY", "FLUX1_KEY_EXPIRY"
ALERTE_JOURS = 15
FORMATS = {"carre": (1024, 1024), "paysage": (1344, 768), "portrait": (768, 1344)}


class ErreurImage(Exception):
    """Echec reel de la generation, avec un message a dire tel quel."""


# ------------------------------------------------------------------ cle et expiration

def cle():
    return env_local.valeur(VAR_CLE).strip()


def date_expiration():
    """Date d'expiration de la cle, ou None (absente). Leve ValueError si mal formee."""
    brut = env_local.valeur(VAR_EXPIRATION).strip()
    if not brut:
        return None
    try:
        return datetime.strptime(brut, "%Y-%m-%d").date()
    except ValueError:
        raise ValueError(f"{VAR_EXPIRATION} doit etre au format AAAA-MM-JJ") from None


def etat_cle(aujourdhui=None):
    """(niveau, message) : niveau = ok | alerte | expiree | absente | inconnue."""
    if not cle():
        return "absente", (f"Generation d'images : {VAR_CLE} est absente du fichier .env, "
                           "la generation d'images ne marchera pas.")
    try:
        fin = date_expiration()
    except ValueError as e:
        return "inconnue", f"Generation d'images : {e}."
    if fin is None:
        return "inconnue", (f"Generation d'images : {VAR_EXPIRATION} absente du .env, je ne peux "
                            "pas surveiller l'expiration de la cle.")
    reste = (fin - (aujourdhui or date.today())).days
    if reste < 0:
        return "expiree", (f"ATTENTION : ta cle NVIDIA (FLUX.1) a expire le {fin:%d/%m/%Y}, il y a "
                           f"{-reste} jour{'s' if -reste > 1 else ''}. Renouvelle-la sur "
                           "build.nvidia.com et mets a jour FLUX1_API_KEY et FLUX1_KEY_EXPIRY.")
    if reste == 0:
        return "alerte", "ATTENTION : ta cle NVIDIA (FLUX.1) expire aujourd'hui."
    if reste < ALERTE_JOURS:
        return "alerte", (f"Ta cle NVIDIA expire dans {reste} jour{'s' if reste > 1 else ''} "
                          f"(le {fin:%d/%m/%Y}).")
    return "ok", f"Cle NVIDIA (FLUX.1) valide jusqu'au {fin:%d/%m/%Y} ({reste} jours)."


# ------------------------------------------------------------------ fichiers

def dossier_sortie():
    dossier = Path(str(reglage("images.dossier", "output/images") or "output/images"))
    return dossier if dossier.is_absolute() else RACINE / dossier


def nom_fichier(description, extension):
    mots = re.sub(r"[^a-z0-9]+", "-", sans_accents(str(description).lower())).strip("-")
    mots = "-".join(mots.split("-")[:7]) or "image"
    return f"{mots}-{datetime.now():%Y%m%d-%H%M%S}{extension}"


def _extension(donnees):
    """Extension d'apres l'en-tete du fichier ; None si ce n'est pas une image."""
    if donnees.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if donnees.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if donnees[:4] == b"RIFF" and donnees[8:12] == b"WEBP":
        return ".webp"
    return None


# ------------------------------------------------------------------ appel

def _detail(reponse):
    """Message d'erreur renvoye par NVIDIA, sans la cle, court."""
    try:
        corps = reponse.json()
        detail = corps.get("detail") or corps.get("title") or corps.get("message") or corps
    except ValueError:
        detail = reponse.text
    texte = str(detail).replace(cle(), "<cle>") if cle() else str(detail)
    return " ".join(texte.split())[:220]


def generer(description, format_image="carre", seed=0, nom=None, au_nouvel_essai=None):
    """Genere l'image et l'enregistre. Renvoie le chemin. Leve ErreurImage sinon :
    rien n'est jamais annonce comme cree si le fichier n'existe pas vraiment."""
    import requests
    description = str(description or "").strip()
    if not description:
        raise ErreurImage("Decris-moi l'image a generer.")
    jeton = cle()
    if not jeton:
        raise ErreurImage(f"La cle {VAR_CLE} est absente du fichier .env : je ne peux pas "
                          "appeler l'API NVIDIA.")
    niveau, message_cle = etat_cle()
    modele = str(reglage("images.modele", MODELE_DEFAUT) or MODELE_DEFAUT).strip().strip("/")
    largeur, hauteur = FORMATS.get(format_image, FORMATS["carre"])
    corps = {
        "prompt": description[:2000],
        "mode": "base",
        "cfg_scale": float(reglage("images.cfg_scale", 3.5) or 3.5),
        "width": largeur, "height": hauteur,
        "seed": int(seed or 0),
        "steps": max(1, min(int(reglage("images.etapes", 30) or 30), 50)),
    }
    delai = max(20, min(int(reglage("images.timeout", 90) or 90), 600))
    LOG.info("images: appel %s%s (%dx%d, %d etapes)", URL_BASE, modele, largeur, hauteur,
             corps["steps"])
    secours = str(reglage("images.modele_secours", MODELE_SECOURS) or "").strip().strip("/")
    tentatives = [(modele, corps)]
    if secours and secours != modele:
        tentatives.append((secours, {"prompt": corps["prompt"], "width": largeur, "height": hauteur,
                                      "seed": corps["seed"], "steps": 4}))
    else:
        tentatives.append((modele, corps))
    reponse = None
    for essai, (nom_modele, charge) in enumerate(tentatives, 1):
        try:
            reponse = requests.post(URL_BASE + nom_modele, json=charge, timeout=delai, headers={
                "Authorization": f"Bearer {jeton}", "Accept": "application/json"})
        except requests.exceptions.Timeout:
            reponse = None
            LOG.warning("images: %s sans reponse en %ss", nom_modele, delai)
        except requests.exceptions.ConnectionError:
            raise ErreurImage("Pas de connexion a l'API NVIDIA (reseau indisponible ou serveur "
                              "injoignable). Aucune image n'a ete creee.") from None
        except requests.exceptions.RequestException as e:
            raise ErreurImage(f"Appel a l'API NVIDIA impossible ({type(e).__name__}). Aucune "
                              "image n'a ete creee.") from None
        # 5xx ou silence : panne ou surcharge de NVIDIA -> un essai sur le modele de secours.
        if (reponse is not None and reponse.status_code < 500) or essai == len(tentatives):
            break
        LOG.warning("images: %s en panne (%s), essai avec %s", nom_modele,
                    "pas de reponse" if reponse is None else reponse.status_code, tentatives[essai][0])
        if au_nouvel_essai:
            au_nouvel_essai(0 if reponse is None else reponse.status_code)
    if reponse is None:
        raise ErreurImage(f"Les serveurs d'images de NVIDIA ne repondent pas (panne de leur cote, "
                          f"pas ta cle). Aucune image n'a ete creee : reessaie plus tard.")
    code = reponse.status_code
    if code != 200:
        detail = _detail(reponse)
        LOG.warning("images: NVIDIA a repondu %s : %s", code, detail)
        if code in (401, 403):
            raison = ("la cle est refusee par NVIDIA (invalide ou expiree"
                      + (f" ; {message_cle}" if niveau == "expiree" else "") + ")")
        elif code == 402:
            raison = "les credits de ton compte NVIDIA sont epuises (quota)"
        elif code == 429:
            raison = "trop de demandes : limite ou quota de l'API NVIDIA depasse, reessaie plus tard"
        elif code == 404:
            raison = (f"le modele « {modele} » n'existe pas sur l'API hebergee de NVIDIA (404) : "
                      "verifie images.modele dans config.yaml")
        elif code == 422:
            raison = f"la requete est refusee par NVIDIA (parametres invalides : {detail})"
        elif code >= 500:
            raison = (f"les serveurs d'images de NVIDIA sont en panne (code {code}), modele de "
                      "secours compris. C'est de leur cote, pas ta cle ni ta demande : "
                      "reessaie plus tard")
        else:
            raison = f"NVIDIA a repondu avec l'erreur {code} ({detail})"
        raise ErreurImage(f"Echec de la generation : {raison}. Aucune image n'a ete creee.")
    try:
        artefact = (reponse.json().get("artifacts") or [])[0]
    except (ValueError, IndexError, AttributeError):
        raise ErreurImage("Reponse inattendue de l'API NVIDIA (pas d'image dedans). Aucune "
                          "image n'a ete creee.") from None
    fin = str(artefact.get("finishReason") or "").upper()
    if fin == "CONTENT_FILTERED":
        raise ErreurImage("NVIDIA a bloque cette image avec son filtre de contenu. Aucune "
                          "image n'a ete creee : reformule la description.")
    if fin and fin != "SUCCESS":
        raise ErreurImage(f"La generation a echoue cote NVIDIA (statut {fin}). Aucune image "
                          "n'a ete creee.")
    try:
        donnees = base64.b64decode(artefact.get("base64") or "", validate=False)
    except (ValueError, TypeError):
        donnees = b""
    extension = _extension(donnees)
    if not extension:
        raise ErreurImage("L'API NVIDIA a renvoye un contenu qui n'est pas une image. Aucune "
                          "image n'a ete creee.")
    dossier = dossier_sortie()
    dossier.mkdir(parents=True, exist_ok=True)
    chemin = dossier / nom_fichier(nom or description, extension)
    chemin.write_bytes(donnees)
    if not chemin.is_file() or chemin.stat().st_size != len(donnees):
        raise ErreurImage(f"L'image n'a pas pu etre enregistree dans {dossier}.")
    LOG.info("images: %s enregistree (%d octets, graine %s)", chemin.name, len(donnees),
             artefact.get("seed"))
    return chemin
