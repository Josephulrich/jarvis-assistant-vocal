"""Generer une image a la voix : « genere une image d'un robot humanoide ».

Appel cloud a l'API NVIDIA (FLUX.1-dev, core/images_nvidia.py), image enregistree dans
output/images/ puis affichee dans la VUE IMAGE du HUD (web/hud_image.html, servie par
hud.py sur /image : progression, image, description, galerie des images precedentes) ;
images.affichage = "visionneuse" pour la visionneuse de Windows a la place. La console
affiche l'appel, le fichier cree, ou l'erreur reelle : jamais « image generee » sans
fichier verifie.
"""
import logging
import os
import re
import threading
import time
from pathlib import Path

from core import images_nvidia
from core.registre import outil
from core.util import sans_accents
from tools.lecteur import console

LOG = logging.getLogger("jarvis.images")

_SYSTEME_PROMPT = (
    "You turn a French image request into ONE English prompt for an image generation model "
    "(FLUX). Keep every element the user asked for, add only useful visual detail (style, "
    "lighting, composition), max 60 words. Answer with the prompt only, no quotes, no "
    "explanation.")


def _prompt_anglais(description):
    """FLUX comprend mieux l'anglais : le modele de conversation traduit et precise.
    En cas d'echec, la description d'origine est envoyee telle quelle."""
    from core.config import reglage
    if not reglage("images.traduire", True):
        return description
    try:
        from core import llm
        reponse = llm.llm().repondre(_SYSTEME_PROMPT, [{"role": "user", "content": description}], [])
        texte = " ".join(getattr(b, "text", "") or "" for b in reponse.content
                         if getattr(b, "type", None) == "text")
        texte = re.sub(r"<think>.*?</think>", "", texte, flags=re.S).strip().strip("\"'")
        if 3 <= len(texte.split()) <= 120:
            return texte
    except Exception:
        LOG.exception("images: traduction du prompt")
    return description


# ------------------------------------------------------------------ vue image (HUD)

_VERROU = threading.Lock()
_ETAT = {"version": 0, "statut": "vide", "message": "", "description": "", "prompt": "",
         "fichier": "", "debut": 0.0}
_VUE = {"t": 0.0}                 # derniere lecture de l'etat par la page (fenetre ouverte ?)
_NOM_SUR = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,150}\.(jpg|jpeg|png|webp)")
TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}


def _maj(**champs):
    with _VERROU:
        _ETAT.update(champs)
        _ETAT["version"] += 1


def galerie(maximum=30):
    """Noms des images generees, la plus recente d'abord."""
    dossier = images_nvidia.dossier_sortie()
    try:
        fichiers = [f for f in dossier.iterdir() if f.is_file() and f.suffix.lower() in TYPES]
    except OSError:
        return []
    fichiers.sort(key=lambda f: f.stat().st_mtime, reverse=True)
    return [f.name for f in fichiers[:maximum]]


def etat_public():
    """Etat lu par la page /image (aucune donnee sensible)."""
    _VUE["t"] = time.time()
    with _VERROU:
        etat = dict(_ETAT)
    etat["galerie"] = galerie()
    if etat["statut"] == "generation":
        etat["ecoule"] = round(time.time() - etat["debut"], 1)
    return etat


def chemin_image(nom):
    """Fichier d'une image generee, d'apres son SEUL nom (jamais un chemin), ou None."""
    nom = str(nom or "")
    if not _NOM_SUR.fullmatch(nom):
        return None
    chemin = images_nvidia.dossier_sortie() / nom
    return chemin if chemin.is_file() and chemin.parent == images_nvidia.dossier_sortie() else None


def _url_vue():
    try:
        import hud
        return f"http://127.0.0.1:{hud.PORT}/image"
    except Exception:
        return "http://127.0.0.1:8770/image"


def ouvrir_vue():
    """Ouvre la vue image du HUD (fenetre Brave dediee), sauf si elle est deja ouverte
    (la page interroge l'etat toutes les secondes). Renvoie False si impossible."""
    if time.time() - _VUE["t"] < 3:
        return True
    try:
        import subprocess
        import webbrowser
        import hud
        if hud._SERVEUR is None:
            hud.demarrer(ouvrir=False)
        if hud.afficher_dans_hud("images"):     # fenetre holographique du HUD Stark
            return True
        exe = hud._navigateur_application()
        if exe:
            subprocess.Popen([exe, f"--app={_url_vue()}", "--window-size=1100,900"], close_fds=True)
        else:
            webbrowser.open(_url_vue())
        return True
    except Exception:
        LOG.exception("images: ouverture de la vue image")
        return False


def _par_hud():
    from core.config import reglage
    return str(reglage("images.affichage", "hud") or "hud").lower() != "visionneuse"


@outil(
    nom="afficher_images",
    description="Ouvre la vue image du HUD avec la derniere image generee et la galerie des "
                "precedentes. Pour 'montre-moi l'image', 'affiche les images generees', "
                "'montre la derniere image'.",
    final=True,
)
def afficher_images() -> str:
    noms = galerie()
    if not noms:
        return "Je n'ai encore genere aucune image."
    with _VERROU:
        if not _ETAT["fichier"]:
            _ETAT.update(fichier=noms[0], statut="pret")
            _ETAT["version"] += 1
    if not ouvrir_vue():
        return "Je n'ai pas pu ouvrir la vue image du HUD."
    console(f"VUE IMAGE ouverte : {_url_vue()} ({len(noms)} image(s))")
    return f"J'affiche la vue image : {len(noms)} image{'s' if len(noms) > 1 else ''} generee{'s' if len(noms) > 1 else ''}."


_DEBUT = {"genere", "generer", "cree", "creer", "dessine", "fais", "fait", "moi", "une", "un",
          "des", "de", "d", "l", "la", "le", "image", "images", "illustration", "photo", "dessin",
          "jarvis", "hey", "nouvelle", "belle", "petite"}


def _nom_court(description):
    """« genere une image d'un robot humanoide » -> « un robot humanoide » (nom du fichier)."""
    mots = re.sub(r"[^a-z0-9]+", " ", sans_accents(str(description).lower())).split()
    while len(mots) > 1 and mots[0] in _DEBUT:
        mots.pop(0)
    return " ".join(mots) or "image"


@outil(
    nom="generer_image",
    description="GENERE UNE IMAGE (illustration, photo, dessin, concept art) a partir d'une "
                "description, par l'API NVIDIA (FLUX.1-dev, cloud), l'enregistre dans "
                "output/images et l'affiche. Pour 'genere une image d'un robot humanoide', "
                "'cree une illustration de...', 'dessine-moi un chat astronaute'. Pas pour un "
                "objet 3D (concevoir_piece).",
    parametres={
        "type": "object",
        "properties": {
            "description": {"type": "string", "description": "Ce que l'image doit montrer."},
            "format": {"type": "string", "enum": ["carre", "paysage", "portrait"],
                       "description": "Cadrage ; carre par defaut."},
        },
        "required": ["description"],
    },
    lent=True,
    phrase_attente="Je genere l'image, ça prend une vingtaine de secondes.",
    final=True,
)
def generer_image(description: str = "", format: str = "carre", **autres) -> str:
    description = str(description or next((v for v in autres.values() if isinstance(v, str)), "")).strip()
    if not description:
        return "Decris-moi l'image a generer."
    par_hud = _par_hud()
    _maj(statut="generation", description=description, prompt="", debut=time.time(),
         message="Traduction de la description...")
    if par_hud:                                  # la fenetre montre la progression
        par_hud = ouvrir_vue()
    prompt = _prompt_anglais(description)
    modele = images_nvidia.reglage("images.modele", images_nvidia.MODELE_DEFAUT)
    console(f"IMAGE : appel de l'API NVIDIA ({modele}) — « {description} »")
    if prompt != description:
        console(f"  prompt envoye : {prompt}")
    _maj(prompt=prompt, message=f"Generation par {modele.split('/')[-1]} (API NVIDIA)...")
    try:
        def nouvel_essai(code):
            console(f"NVIDIA en erreur {code} (panne passagere) : nouvel essai...")
            _maj(message=f"NVIDIA en erreur {code} : nouvel essai...")
        chemin = images_nvidia.generer(prompt, format if format in images_nvidia.FORMATS else "carre",
                                       nom=_nom_court(description), au_nouvel_essai=nouvel_essai)
    except images_nvidia.ErreurImage as e:
        console(f"ECHEC de la generation d'image : {e}")
        _maj(statut="erreur", message=str(e))
        return str(e)
    console(f"IMAGE CREEE (verifiee) : {chemin} ({chemin.stat().st_size // 1024} Ko)")
    _maj(statut="pret", fichier=chemin.name, message=f"Enregistree : output/images/{chemin.name}")
    if par_hud:
        console(f"affichee dans la vue image du HUD : {_url_vue()}")
        return f"L'image est generee et enregistree : {chemin.name}. Elle est affichee dans le HUD."
    try:
        os.startfile(str(chemin))
        console(f"ouverte avec la visionneuse de Windows : {chemin.name}")
        affichee = " Je l'affiche."
    except OSError as e:
        console(f"ECHEC de l'affichage : {e}")
        affichee = f" Je n'ai pas pu l'afficher ({e}), elle est dans output/images."
    return f"L'image est generee et enregistree : {chemin.name}.{affichee}"


# ------------------------------------------------------------------ routage direct

_VERBES = r"(genere|generer|generes|cree|creer|crees|dessine|dessiner|fais|fait|faire|produis|imagine|realise|peins)"
_OBJETS = r"(image|images|illustration|illustrations|photo|photos|dessin|dessins|peinture|tableau|portrait|logo|affiche|wallpaper|fond d ecran|concept art|visuel|poster)"
_DEMANDE = re.compile(rf"^(?:moi )?{_VERBES}(?: moi)? (?:une?|des|l|la|le|d)? ?(?:nouvelle |nouvel |petite |belle )?{_OBJETS}\b")


def router_image(phrase, piece=""):
    """« genere une image d'un robot », « dessine-moi un chat astronaute »,
    « montre-moi les images generees »."""
    if piece:
        return None
    texte = " ".join(re.sub(r"[^a-z0-9]+", " ", sans_accents(str(phrase or "").lower())).split())
    if re.fullmatch(r"(?:jarvis )?(montre|affiche|ouvre|revois)(?: moi)? (?:l |la |les |mes |ma )?"
                    r"(derniere |dernieres )?(images?|galerie|illustrations?)(?: generees?)?"
                    r"(?: que tu as (generees?|faites?|creees?))?(?: dans le hud)?", texte):
        return "afficher_images", {}
    for prefixe in ("hey jarvis ", "jarvis ", "est ce que tu peux ", "tu peux ", "peux tu ",
                    "je veux que tu ", "je voudrais que tu ", "j aimerais que tu "):
        if texte.startswith(prefixe):
            texte = texte[len(prefixe):]
    mecanique = {"piece", "support", "equerre", "boitier", "plaque", "vis", "ecrou", "boulon",
                 "rondelle", "engrenage", "entretoise", "bride", "axe", "pcb", "stl", "step",
                 "cao", "prothese"}
    if " 3d" in f" {texte}" or set(texte.split()) & mecanique:
        return None                                   # objet a modeliser : la CAO
    m = _DEMANDE.match(texte)
    dessine = re.match(r"^(?:moi )?dessine(?: moi)? (?:une?|des) ", texte)
    if not m and not dessine:
        return None
    description = re.sub(r"^\s*(hey\s+)?jarvis[\s,:]*", "", str(phrase).strip(), flags=re.I)
    format_image = ("paysage" if re.search(r"\b(paysage|panoramique|fond d ecran|wallpaper|16 9)\b", texte)
                    else "portrait" if re.search(r"\b(portrait|vertical|verticale|9 16|telephone)\b", texte)
                    else "carre")
    return "generer_image", {"description": description, "format": format_image}
