"""Fichiers locaux : jouer un audio ou une video, ouvrir une image, lire / resumer /
interroger un PDF, un Word (.docx) ou un texte.

Tout est local et deja installe : mpv.net (lecteur, pilote comme pour YouTube), la
visionneuse d'images de Windows, pypdf, et la bibliotheque standard pour Word. Chaque
ouverture est affichee dans la console avec le chemin reel ; un fichier illisible est
signale tel quel, jamais « c'est fait » sans avoir verifie.

Le fichier est un chemin, ou une description : « le pdf rapport de stage de mes
documents », « la video vacances de mon dossier Videos » (voir core/fichiers_locaux.py).
Le dernier document lu reste en memoire : « que dit-il sur les delais ? ».
"""
import logging
import os
import re
import time
from pathlib import Path

from core import fichiers_locaux as fl
from core.config import reglage
from core.registre import outil
from core.util import sans_accents
from tools.lecteur import console

LOG = logging.getLogger("jarvis.fichiers")

# Document courant (questions de suivi, « lis la suite ») : chemin, texte, position lue.
_DOC = {"chemin": None, "texte": "", "pages": 0, "position": 0, "t": 0.0}
DELAI_DOC = 1800                  # 30 min : « il », « le document » designent encore celui-ci
LONGUEUR_LECTURE = 1400           # caracteres lus a voix haute d'un coup (~1 min 30)


# ------------------------------------------------------------------ medias

@outil(
    nom="jouer_fichier_media",
    description="Joue un fichier AUDIO ou VIDEO de l'ordinateur (mp3, wav, flac, m4a, mp4, "
                "mkv, avi, mov...) dans le lecteur mpv.net, avec pause, reprise, stop et "
                "volume ensuite (controler_media). Pour 'joue le fichier concert.mp4 de mes "
                "videos', 'lance l'audio reunion de mes telechargements', 'joue "
                "C:\\\\Musique\\\\titre.flac'. Pas pour YouTube (lire_musique).",
    parametres={
        "type": "object",
        "properties": {
            "fichier": {"type": "string",
                        "description": "Chemin complet, OU description avec le nom et le dossier "
                                       "(« concert de mes videos »), OU vide pour le plus recent."},
        },
    },
    lent=True,
    phrase_attente="J'ouvre le fichier.",
    final=True,
    affichage="toujours",
)
def jouer_fichier_media(fichier: str = "", **autres) -> str:
    from tools import lecteur
    demande = str(fichier or next(iter(autres.values()), "") or "")
    voulus = _types_voulus(demande, ("audio", "video"))
    chemin, raison = fl.trouver(demande, voulus)
    if chemin is None:
        console("FICHIER introuvable ou illisible : " + raison)
        return raison
    if lecteur.mpvnet_exe() is None:
        console("ERREUR : mpv.net introuvable")
        return "mpv.net n'est pas installe : je ne peux pas jouer ce fichier."
    video = fl.type_de(chemin) == "video"
    console(f"FICHIER LOCAL ({'video' if video else 'audio'}) : {chemin}")
    ok, detail = lecteur.jouer(str(chemin), chemin.name, video=video)
    if not ok:
        console(f"ECHEC de la lecture : {detail}")
        return f"Je n'ai pas reussi a jouer {chemin.name} : {detail}."
    console(("VIDEO" if video else "LECTURE") + f" EN COURS (verifiee) : {chemin.name}")
    lecteur._hud(chemin.stem)
    return (f"Je joue {chemin.stem}." + (" La video s'ouvre." if video else "")
            + " Dis pause, reprends, stop, monte ou baisse le son.")


@outil(
    nom="ouvrir_image",
    description="Ouvre une IMAGE de l'ordinateur (jpg, png, gif, webp...) avec la visionneuse "
                "de Windows. Pour 'ouvre la photo plage de mes images', 'montre l'image "
                "C:\\\\...\\\\schema.png'. Ne decrit pas l'image (pas de modele de vision).",
    parametres={
        "type": "object",
        "properties": {
            "fichier": {"type": "string",
                        "description": "Chemin complet, OU description (nom + dossier), OU vide."},
        },
    },
    final=True,
)
def ouvrir_image(fichier: str = "", **autres) -> str:
    demande = str(fichier or next(iter(autres.values()), "") or "")
    chemin, raison = fl.trouver(demande, ("image",))
    if chemin is None:
        console("IMAGE introuvable ou illisible : " + raison)
        return raison
    console(f"IMAGE : {chemin}")
    try:
        os.startfile(str(chemin))                     # visionneuse par defaut de Windows
    except OSError as e:
        console(f"ECHEC de l'ouverture : {e}")
        return f"Windows n'a pas pu ouvrir {chemin.name} : {e}."
    console(f"ouverte avec la visionneuse de Windows : {chemin.name}")
    return f"J'ai ouvert {chemin.name} avec la visionneuse de Windows."


# ------------------------------------------------------------------ documents

def _charger(demande):
    """Document demande (ou courant si la demande ne nomme rien). (texte, chemin) ou raison."""
    mots = fl.mots_du_nom(demande)
    courant = _DOC["chemin"] is not None and fl.recent(_DOC["t"], DELAI_DOC)
    if courant and not mots and not fl.dossiers_cites(demande) and not _a_un_chemin(demande):
        _DOC["t"] = time.time()
        return _DOC["texte"], _DOC["chemin"], ""
    chemin, raison = fl.trouver(demande, _types_voulus(demande, ("pdf", "word", "texte", "image")))
    if chemin is None:
        console("DOCUMENT introuvable ou illisible : " + raison)
        return "", None, raison
    if fl.type_de(chemin) == "image":
        console(f"OCR de l'image {chemin.name} (Tesseract, {_langues()})...")

    def progression(page, total):
        console(f"OCR du PDF scanne {chemin.name} : page {page}/{total}...")
    try:
        texte, pages = fl.extraire_texte(chemin, progression)
    except ValueError as e:
        console(f"DOCUMENT illisible : {chemin} : {e}")
        return "", None, f"Je ne peux pas lire {chemin.name} : {str(e).rstrip('.')}."
    _DOC.update(chemin=chemin, texte=texte, pages=pages, position=0, t=time.time())
    ocr = fl.DERNIERE_OCR["resultat"]
    _DOC["ocr"] = ocr
    console(f"DOCUMENT : {chemin} ({fl.type_de(chemin).upper()}"
            + (f", {pages} pages" if pages else "") + f", {len(texte)} caracteres"
            + (f", OCR : {ocr.mots} mots, confiance {ocr.confiance:.0f} %"
               + (f", {ocr.pages_lues}/{ocr.pages} pages lues" if ocr.pages > 1 else "")
               if ocr else "") + ")")
    return texte, chemin, ""


def _langues():
    from core import ocr
    return ocr.langues() or "?"


def _avertissement_ocr():
    """Ce que l'utilisateur doit savoir d'un texte reconnu par OCR (fiabilite)."""
    ocr = _DOC.get("ocr")
    if not ocr:
        return ""
    note = f"Texte reconnu par OCR ({ocr.mots} mots"
    if ocr.pages_lues and ocr.pages_lues < ocr.pages:
        note += f", seulement les {ocr.pages_lues} premieres pages sur {ocr.pages}"
    note += ")"
    if ocr.confiance < 60:
        note += ", qualite faible : il peut y avoir des erreurs de lecture"
    return note + ". "


def _a_un_chemin(demande):
    return bool(re.search(r"[A-Za-z]:[\\/]|~[\\/]", str(demande)))


def _types_voulus(demande, defaut):
    """Types nommes dans la demande (« le pdf », « la video »), sinon `defaut`."""
    mots = set(fl._norm(demande).split())
    nommes = []
    for genre, indices in (("image", {"image", "photo", "png", "jpg", "jpeg", "capture", "scan",
                                      "screenshot", "tiff", "bmp", "webp"}),
                           ("pdf", {"pdf"}), ("word", {"word", "docx"}),
                           ("texte", {"txt", "texte", "md"}), ("video", {"video", "film", "mp4", "mkv",
                           "avi", "mov", "webm"}), ("audio", {"audio", "mp3", "wav", "flac", "m4a",
                           "ogg", "chanson", "musique", "morceau", "enregistrement"})):
        if genre in defaut and mots & indices:
            nommes.append(genre)
    return tuple(nommes) or tuple(defaut)


def _morceau_a_lire(texte, debut):
    fin = min(len(texte), debut + LONGUEUR_LECTURE)
    if fin < len(texte):
        coupe = max(texte.rfind(". ", debut, fin), texte.rfind("\n", debut, fin))
        if coupe > debut + LONGUEUR_LECTURE // 2:
            fin = coupe + 1
    return texte[debut:fin].strip(), fin


def _pour_la_voix(texte):
    """Reperes de page dits, lignes de mise en page recollees (pas de longs silences)."""
    texte = re.sub(r"\[page (\d+)\]\n?", r"Page \1. ", texte)
    texte = re.sub(r"\s*\n\s*", " ", texte)
    return re.sub(r" {2,}", " ", texte).strip()


@outil(
    nom="lire_document",
    description="Lit a voix haute un document de l'ordinateur : PDF, Word (.docx) ou texte. "
                "Pour 'lis le pdf rapport de mes documents', 'lis-moi le fichier Word contrat', "
                "'lis C:\\\\...\\\\cours.pdf'. suite=true pour 'lis la suite' du document courant.",
    parametres={
        "type": "object",
        "properties": {
            "fichier": {"type": "string",
                        "description": "Chemin, OU description (nom + dossier), OU vide = "
                                       "document courant."},
            "suite": {"type": "boolean", "description": "true = continuer la lecture en cours."},
        },
    },
    final=True,
)
def lire_document(fichier: str = "", suite: bool = False, **autres) -> str:
    demande = str(fichier or "")
    if suite:
        if _DOC["chemin"] is None:
            return "Aucun document n'est en cours de lecture."
        texte, chemin = _DOC["texte"], _DOC["chemin"]
    else:
        texte, chemin, raison = _charger(demande)
        if chemin is None:
            return raison
        _DOC["position"] = 0
    if _DOC["position"] >= len(texte):
        return f"J'ai fini de lire {chemin.name}."
    debut = _DOC["position"]
    extrait, fin = _morceau_a_lire(texte, debut)
    _DOC.update(position=fin, t=time.time())
    console(f"lecture de {chemin.name} : caracteres {debut} a {fin} sur {len(texte)}")
    entete = "" if debut else (_avertissement_ocr() + f"{chemin.stem}"
                               + (f", {_DOC['pages']} pages" if _DOC["pages"] else "") + ". ")
    reste = len(texte) - fin
    queue = (f" ... Il reste environ {max(1, round(reste / 900))} minutes de lecture : dis "
             "« lis la suite », ou demande-moi un resume." if reste > 0 else " Fin du document.")
    return entete + _pour_la_voix(extrait) + queue


@outil(
    nom="ouvrir_document",
    description="Ouvre un PDF, un Word (.docx) ou un texte de l'ordinateur a l'ecran (logiciel "
                "par defaut de Windows) et le garde en memoire pour le lire, le resumer ou "
                "repondre a des questions. Pour 'ouvre le pdf facture de mes telechargements'.",
    parametres={
        "type": "object",
        "properties": {
            "fichier": {"type": "string", "description": "Chemin, OU description (nom + dossier)."},
        },
    },
    final=True,
)
def ouvrir_document(fichier: str = "", **autres) -> str:
    texte, chemin, raison = _charger(str(fichier or ""))
    if chemin is None:
        return raison
    try:
        os.startfile(str(chemin))
    except OSError as e:
        console(f"ECHEC de l'ouverture : {e}")
        return (f"Windows n'a pas pu afficher {chemin.name} ({e}), mais je l'ai lu : je peux le "
                "lire a voix haute, le resumer ou repondre a tes questions.")
    console(f"ouvert avec le logiciel par defaut de Windows : {chemin.name}")
    pages = f", {_DOC['pages']} pages" if _DOC["pages"] else ""
    return (f"J'ai ouvert {chemin.name}{pages}. Je peux le lire a voix haute, le resumer ou "
            "repondre a tes questions dessus.")


@outil(
    nom="extraire_texte",
    description="Extrait le texte d'une IMAGE (png, jpg, capture, photo de document), d'un PDF "
                "scanne ou de tout document, par reconnaissance de texte (OCR Tesseract, francais "
                "+ anglais) si besoin, l'enregistre en .txt et l'affiche. Pour 'extrais le texte "
                "de l'image facture', 'affiche le texte du pdf scanne contrat', 'transcris la "
                "capture'. Pour le lire a voix haute : lire_document ; le resumer : resumer_document.",
    parametres={
        "type": "object",
        "properties": {
            "fichier": {"type": "string",
                        "description": "Chemin, OU description (nom + dossier), OU vide = document courant."},
        },
    },
    lent=True,
    phrase_attente="Je reconnais le texte, un instant.",
    final=True,
)
def extraire_texte(fichier: str = "", **autres) -> str:
    texte, chemin, raison = _charger(str(fichier or ""))
    if chemin is None:
        return raison
    from core.config import reglage
    dossier = Path(str(reglage("fichiers.dossier_textes", "output/textes") or "output/textes"))
    if not dossier.is_absolute():
        dossier = Path(__file__).resolve().parent.parent / dossier
    dossier.mkdir(parents=True, exist_ok=True)
    sortie = dossier / f"{chemin.stem}.txt"
    sortie.write_text(texte, encoding="utf-8")
    console(f"TEXTE EXTRAIT : {sortie} ({len(texte)} caracteres)")
    console("----- debut du texte -----")
    console(texte[:1500] + ("\n[...]" if len(texte) > 1500 else ""))
    console("----- fin de l'extrait -----")
    try:
        os.startfile(str(sortie))
        affiche = " Je l'affiche dans le Bloc-notes."
    except OSError as e:
        affiche = f" Je n'ai pas pu l'afficher ({e}) ; il est dans {sortie.parent.name}."
    mots = len(texte.split())
    return (f"{_avertissement_ocr()}J'ai extrait {mots} mots de {chemin.name}, enregistres dans "
            f"{sortie.name}.{affiche} Je peux aussi le lire a voix haute ou le resumer.")


_SYSTEME_RESUME = (
    "Tu resumes un document en francais pour qu'il soit ecoute a voix haute : 5 a 8 phrases "
    "claires, sans liste a puces ni markdown, avec les points essentiels, chiffres et dates "
    "importants. N'invente rien : uniquement ce qui est dans le texte.")
_SYSTEME_QUESTION = (
    "Tu es un ingenieur qui consulte une documentation (datasheet, manuel, notice, rapport) "
    "pour l'utilisateur. Reponds en francais, en 1 a 5 phrases pour une lecture a voix haute, "
    "sans markdown. Utilise UNIQUEMENT les extraits fournis (ils peuvent etre en anglais : "
    "traduis). Donne la valeur ou l'info utile avec ses unites et conditions. Si l'utilisateur "
    "decrit un PROBLEME, donne ce que la documentation dit d'utile pour le resoudre (broches, "
    "configuration, limites, valeurs a verifier). S'il y a plusieurs possibilites (plusieurs "
    "broches, plusieurs boitiers), cite-les TOUTES. Termine TOUJOURS par « Ou : page N, section "
    "X » en recopiant le repere [page N, section X] de l'extrait utilise. Si la reponse n'est "
    "pas dans les extraits, dis exactement : « La documentation ne le dit pas dans les "
    "passages que j'ai trouves. » N'invente aucune valeur.")


def _repondre_document(texte, chemin, question):
    """Reponse d'apres les meilleurs passages, avec la page et la section. Renvoie
    (reponse, page citee ou None)."""
    from core import recherche_doc as rd
    from core.fichiers_locaux import _cle_cache
    index = rd.index_pour(_cle_cache(chemin), texte)
    mots = rd.mots_cles(question, _demander_modele if reglage_doc("traduire_mots", True) else None)
    passages = index.passages_pour(mots, 9000, 8, question=question)
    if not passages:
        console(f"question sur {chemin.name} : aucun passage ne correspond ({', '.join(mots[:8])})")
        return ("La documentation ne le dit pas dans les passages que j'ai trouves (aucun "
                f"passage de {chemin.name} ne parle de {', '.join(mots[:4])})."), None
    console(f"question sur {chemin.name} : mots {', '.join(mots[:10])}")
    for p in passages[:4]:
        console(f"  passage retenu : {p.ou} (score {p.score:.1f})")
    reponse = _demander_modele(_SYSTEME_QUESTION, f"Document « {chemin.name} ».\n\nExtraits :\n"
                               f"{rd.formater(passages)}\n\nQuestion : {question}")
    reponse = re.sub(r"\[\s*(page \d+[^\]]*)\]", r"\1", reponse)
    reponse = re.sub(r" +([.,;:!?])", r"\1", re.sub(r" {2,}", " ", reponse)).strip()
    if not reponse:
        return "Le modele n'a rien renvoye.", None
    cite = re.search(r"\bpage (\d+)", reponse, re.I)
    ne_sait_pas = "ne le dit pas" in reponse
    page = int(cite.group(1)) if cite else (None if ne_sait_pas else passages[0].page)
    if page and not cite and not ne_sait_pas:
        reponse += f" Ou : {passages[0].ou}."
    if not reponse.endswith((".", "!", "?")):
        reponse += "."
    return reponse, page


def reglage_doc(cle, defaut):
    from core.config import reglage
    return reglage(f"fichiers.{cle}", defaut)


def ouvrir_a_la_page(chemin, page):
    """Ouvre le PDF a la page citee (visionneuse PDF de Brave : fichier#page=N)."""
    if not page or Path(chemin).suffix.lower() != ".pdf" or not reglage_doc("ouvrir_page", True):
        return False
    try:
        from core import ouvrir_web
        exe = ouvrir_web.brave_exe()
        url = Path(chemin).resolve().as_uri() + f"#page={int(page)}"
        if exe:
            import subprocess
            subprocess.Popen([exe, url], close_fds=True)
        else:
            os.startfile(str(chemin))
            return False
        console(f"PDF ouvert a la page {page} : {chemin}")
        return True
    except Exception:
        LOG.exception("fichiers: ouverture a la page")
        return False


def _demander_modele(systeme, contenu):
    """Le modele actif de Jarvis, avec un contexte assez grand pour un document (Ollama
    garde sinon 4096 jetons et tronquerait le texte en silence)."""
    from core import llm
    from core.routage import mode_actuel
    if mode_actuel() == "local":
        import requests
        fournisseur = llm.OllamaProvider()
        modele = fournisseur.secours or fournisseur.modele    # un document reste sur le PC
        corps = {"model": modele, "stream": False, "think": llm.reflexion_ollama(modele),
                 "messages": [{"role": "system", "content": systeme},
                              {"role": "user", "content": contenu}],
                 # meme fenetre que la conversation par defaut : une autre valeur force
                 # Ollama a recharger le modele (plusieurs secondes) a chaque document
                 "options": {"temperature": 0.2,
                             "num_ctx": int(reglage("fichiers.contexte", 0) or llm.contexte_ollama()),
                             **llm.couches_gpu()}}
        r = requests.post(f"{fournisseur.hote}/api/chat", json=corps,
                          timeout=int(reglage("fichiers.timeout", 240) or 240))
        if r.status_code >= 400:
            raise RuntimeError(f"Ollama a renvoye l'erreur {r.status_code}")
        texte = ((r.json().get("message") or {}).get("content") or "").strip()
    else:
        reponse = llm.llm().repondre(systeme, [{"role": "user", "content": contenu}], [])
        texte = " ".join(getattr(b, "text", "") or "" for b in reponse.content
                         if getattr(b, "type", None) == "text").strip()
    texte = re.sub(r"<think>.*?</think>", "", texte, flags=re.S)
    return re.sub(r"[*#_`]+", "", texte).strip()


@outil(
    nom="resumer_document",
    description="Resume un PDF, un Word (.docx) ou un texte de l'ordinateur. Pour 'resume le "
                "pdf rapport de mes telechargements', 'fais-moi un resume du document "
                "contrat', 'resume-le' (document courant).",
    parametres={
        "type": "object",
        "properties": {
            "fichier": {"type": "string",
                        "description": "Chemin, OU description (nom + dossier), OU vide = "
                                       "document courant."},
        },
    },
    lent=True,
    phrase_attente="Je lis le document, une petite minute.",
    final=True,
)
def resumer_document(fichier: str = "", **autres) -> str:
    texte, chemin, raison = _charger(str(fichier or ""))
    if chemin is None:
        return raison
    taille = 9000
    morceaux = fl.decouper(texte, taille, 0)
    limite = int(reglage("fichiers.morceaux_max", 8) or 8)
    tronque = len(morceaux) > limite
    console(f"resume de {chemin.name} : {len(morceaux)} morceau(x)"
            + (f", seuls les {limite} premiers" if tronque else ""))
    try:
        if len(morceaux) == 1:
            resume = _demander_modele(_SYSTEME_RESUME, f"Document « {chemin.name} » :\n\n{texte}")
        else:
            partiels = [_demander_modele(_SYSTEME_RESUME, f"Partie {i} de « {chemin.name} » :\n\n{m}")
                        for i, m in enumerate(morceaux[:limite], 1)]
            resume = _demander_modele(
                _SYSTEME_RESUME, "Voici les resumes successifs des parties d'un document. "
                "Fais-en un seul resume coherent :\n\n" + "\n\n".join(partiels))
    except Exception as e:
        LOG.exception("fichiers: resume")
        console(f"ECHEC du resume : {e}")
        return f"Je n'ai pas pu resumer {chemin.name} : le modele ne repond pas ({e})."
    if not resume:
        return f"Le modele n'a rien renvoye pour {chemin.name}."
    fin = (f" (Resume des {limite} premieres parties sur {len(morceaux)} : le document est "
           "long.)" if tronque else "")
    return f"{_avertissement_ocr()}Resume de {chemin.stem} : {resume}{fin}"


@outil(
    nom="question_document",
    description="Repond a une question sur le contenu d'un PDF, d'un Word (.docx) ou d'un "
                "texte de l'ordinateur, d'apres son texte. Pour 'dans le pdf contrat, quelle "
                "est la date de fin ?', 'que dit le document sur les conges ?', 'et le "
                "montant ?' (document courant).",
    parametres={
        "type": "object",
        "properties": {
            "question": {"type": "string", "description": "La question posee."},
            "fichier": {"type": "string",
                        "description": "Chemin ou description du document ; vide = document courant."},
        },
        "required": ["question"],
    },
    lent=True,
    phrase_attente="Je cherche dans le document.",
    final=True,
)
def question_document(question: str = "", fichier: str = "", **autres) -> str:
    question = str(question or "").strip()
    if not question:
        return "Quelle est ta question sur le document ?"
    texte, chemin, raison = _charger(str(fichier or ""))
    if chemin is None:
        return raison if fichier else (raison + " Dis-moi de quel document il s'agit.")
    try:
        reponse, page = _repondre_document(texte, chemin, question)
    except Exception as e:
        LOG.exception("fichiers: question")
        console(f"ECHEC de la question : {e}")
        return f"Je n'ai pas pu interroger {chemin.name} : le modele ne repond pas ({e})."
    if page and ouvrir_a_la_page(chemin, page):
        reponse += f" Je t'ouvre la page {page}."
    return _avertissement_ocr() + reponse


@outil(
    nom="consulter_documentation",
    description="Repond a une question ou a un PROBLEME technique en consultant la "
                "documentation sur le PC (datasheet, manuel, notice) : prend le document "
                "ouvert s'il est concerne, sinon TROUVE la datasheet du composant cite sur le "
                "PC, l'ouvre, et repond avec l'info utile en precisant la page et la section. "
                "Pour 'j'ai un probleme avec l'UART de mon STM32', 'quelle est la tension max "
                "du LM317', 'ouvre la datasheet du STM32 et dis-moi la frequence max'.",
    parametres={
        "type": "object",
        "properties": {
            "question": {"type": "string", "description": "La question ou le probleme, avec le composant."},
            "document": {"type": "string", "description": "Document precis a consulter (facultatif)."},
        },
        "required": ["question"],
    },
    lent=True,
    phrase_attente="Je regarde dans la documentation.",
    final=True,
)
def consulter_documentation(question: str = "", document: str = "", **autres) -> str:
    from core import recherche_doc as rd
    question = str(question or next((v for v in autres.values() if isinstance(v, str)), "")).strip()
    if not question:
        return "Quelle est ta question ou ton probleme ?"
    chemin = None
    if document:
        texte, chemin, raison = _charger(str(document))
        if chemin is None:
            return raison
    elif _DOC["chemin"] is not None and fl.recent(_DOC["t"], DELAI_DOC):
        from core.fichiers_locaux import _cle_cache
        index = rd.index_pour(_cle_cache(_DOC["chemin"]), _DOC["texte"])
        if rd.pertinent(index, question) and not _composants_absents(question, _DOC["texte"]):
            texte, chemin = _DOC["texte"], _DOC["chemin"]
            _DOC["t"] = time.time()
    if chemin is None:
        trouve = trouver_documentation(question)
        if trouve is None and _DOC["chemin"] is not None and fl.recent(_DOC["t"], DELAI_DOC):
            trouve = _DOC["chemin"]               # rien d'autre sur le PC : le document ouvert
        if trouve is None:
            references = " ".join(_references(question)) or " ".join(rd.mots_simples(question)[:3])
            from tools import recherche
            recherche._WEB.update(requete=f"{references} datasheet", t=time.time())
            console(f"DOCUMENTATION introuvable sur le PC pour « {references} »")
            return (f"Je n'ai pas trouve de documentation pour {references} sur ton PC. Veux-tu "
                    "que je cherche la datasheet sur Internet ?")
        texte, chemin, raison = _charger(str(trouve))
        if chemin is None:
            return raison
        console(f"DOCUMENTATION choisie : {chemin}")
    try:
        reponse, page = _repondre_document(texte, chemin, question)
    except Exception as e:
        LOG.exception("fichiers: consulter_documentation")
        return f"J'ai trouve {chemin.name}, mais le modele ne repond pas ({e})."
    ouverte = ouvrir_a_la_page(chemin, page) if page else False
    if not ouverte:
        try:
            os.startfile(str(chemin))
        except OSError:
            pass
    source = f"D'apres {chemin.name}" + (", que je t'ouvre a la page " + str(page) if ouverte
                                        else ", que je t'ouvre") + " : "
    return _avertissement_ocr() + source + reponse


_MOTS_DOC = re.compile(r"(datasheet|data sheet|fiche technique|manuel|manual|notice|reference|"
                       r"guide|user|doc|documentation|ds\d*|rm\d+|an\d+)", re.I)
_EXT_DOC = (".pdf", ".docx", ".txt", ".md")


def _references(question):
    """Noms de composants dits : lettres + chiffres (STM32, LM317, ESP32, NEMA17, ATmega328)."""
    return [m for m in re.findall(r"[a-z0-9]+", fl._norm(question))
            if re.search(r"[a-z]", m) and re.search(r"\d", m) and len(m) >= 4]


def _composants_absents(question, texte):
    """Vrai si la question cite un composant que le document courant ne mentionne pas
    (on ne repond pas sur le STM32 avec la datasheet du LM317)."""
    references = _references(question)
    if not references:
        return False
    if _DOC["chemin"] is not None and texte is _DOC["texte"]:     # tout le document, via son index
        from core import recherche_doc as rd
        from core.fichiers_locaux import _cle_cache
        try:
            connus = rd.index_pour(_cle_cache(_DOC["chemin"]), texte).frequences
            return any(r not in connus and not any(m.startswith(r[:5]) for m in connus if len(r) >= 5)
                       for r in references)
        except OSError:
            pass
    bas = fl._norm(texte)
    return any(r not in bas and r[:5] not in bas for r in references)


def trouver_documentation(question):
    """La documentation la plus probable sur le PC pour la question (ou None) : nom qui
    contient le composant, de preference une datasheet / un manuel."""
    from core import recherche_fichiers as rf
    references = _references(question)
    if not references:
        return None
    candidats = {}
    for reference in references:
        for t in rf.chercher(reference, extensions=_EXT_DOC, maximum=30).fichiers:
            if not t.dossier:
                candidats.setdefault(t.chemin, set()).add(reference)
    if not candidats:
        return None
    def nature(nom):
        """3 datasheet (brochage, valeurs electriques), 2 manuel de reference, 1 notice ou
        guide, 0 autre document."""
        nom = nom.lower()
        if re.search(r"datasheet|data sheet|fiche technique|(^|[^a-z])ds\d", nom):
            return 3
        if re.search(r"manual|manuel|reference|(^|[^a-z])rm\d", nom):
            return 2
        return 1 if _MOTS_DOC.search(nom) else 0

    def note(chemin):
        # Le plus de composants cites dans le nom, puis datasheet > manuel > notice, puis
        # le nom le plus court (« stm32f407vg datasheet » avant « tuto stm32 uart dma »).
        return (len(candidats[chemin]), nature(chemin.stem), -len(chemin.stem))
    return max(candidats, key=note)


# ------------------------------------------------------------------ routage direct

_VERBES_JOUER = {"joue", "jouer", "joues", "lance", "lancer", "mets", "met", "ecoute",
                 "ecouter", "regarde", "regarder", "passe", "demarre"}
_VERBES_OUVRIR = {"ouvre", "ouvrir", "affiche", "afficher", "montre", "montrer", "visualise"}
_VERBES_LIRE = {"lis", "lire", "lit", "relis"}
_VERBES_RESUMER = {"resume", "resumer", "resumes", "synthetise"}
_VERBES_EXTRAIRE = {"extrais", "extraire", "extrait", "transcris", "transcrire", "recopie",
                    "recupere", "ocr", "numerise"}
_MOTS_LOCAUX = {"fichier", "fichiers", "dossier", "ordinateur", "pc", "local", "locale", "scanne",
                "scan", "capture",
                "telechargements", "telechargement", "documents", "document", "bureau", "pdf",
                "word", "docx"}
_EXT_MOTS = {e.lstrip(".") for exts in fl.EXTENSIONS.values() for e in exts} | {
    e.lstrip(".") for e in fl.NON_LISIBLES}
_PREFIXES = ("hey jarvis ", "jarvis ", "est ce que tu peux ", "tu peux ", "peux tu ",
             "je veux que tu ", "je voudrais que tu ", "j aimerais que tu ", "s il te plait ")


def _local(texte, mots, phrase):
    """La demande vise-t-elle un fichier de l'ordinateur (et pas YouTube) ?"""
    from core.cad_bibliotheque import chemin_dans_texte
    if chemin_dans_texte(phrase) is not None:
        return True
    if set(mots) & (_MOTS_LOCAUX | _EXT_MOTS):
        return True
    # « affiche le texte de l'image facture » : le texte d'un fichier image ou scanne.
    if "texte" in mots and set(mots) & {"image", "photo", "capture", "scan", "pdf", "document"}:
        return True
    # « lis mon rapport de stage », « ouvre ma datasheet » : un possessif avec un verbe de
    # lecture designe un fichier a moi (pas « joue ma playlist », qui reste a Spotify).
    if mots and mots[0] in _VERBES_LIRE | _VERBES_OUVRIR | _VERBES_RESUMER and re.search(
            r"\b(mon|ma|mes)\b", texte):
        return True
    return bool(re.search(r"\b(?:mes|mon|ma|du|dans|sur)\s+(?:musique|musiques|videos|images|"
                          r"photos|bureau|telechargements|documents)\b", texte))


def router_fichiers(phrase, piece=""):
    """Route sans le modele de conversation les demandes claires sur un fichier local."""
    if piece:                                     # un satellite n'a ni ecran ni fichiers
        return None
    texte = " ".join(re.sub(r"[^a-z0-9]+", " ", sans_accents(str(phrase or "").lower())).split())
    for prefixe in _PREFIXES:
        if texte.startswith(prefixe):
            texte = texte[len(prefixe):]
    mots = texte.split()
    while mots and mots[0] in ("moi", "me", "m"):
        mots = mots[1:]
    if not mots:
        return None
    from tools import lecteur
    # Volume du lecteur quand il joue (YouTube ou fichier).
    if lecteur.actif() and re.search(r"\b(monte|augmente|baisse|diminue|reduis)\b.*\b(son|volume)\b"
                                     r"|\b(plus|moins) fort\b", texte):
        sens = "baisser" if re.search(r"\b(baisse|diminue|reduis|moins)\b", texte) else "monter"
        return "controler_media", {"action": sens}
    # « stop » arrete vraiment le lecteur de Jarvis (la pause reste « pause »).
    if lecteur.actif() and re.fullmatch(r"(stop|stoppe|arrete|arrete tout|ferme le lecteur|"
                                        r"(stop|arrete|coupe) (la |le )?(lecture|lecteur|video|"
                                        r"film|fichier|audio|musique))", " ".join(mots)):
        return "controler_media", {"action": "stop"}
    courant = _DOC["chemin"] is not None and fl.recent(_DOC["t"], DELAI_DOC)
    # Question sur le document courant : « dans le document, quel est le loyer ? »,
    # « que dit-il sur les conges ? », « et le budget ? ».
    interrogatif = re.search(r"\b(quel|quelle|quels|quelles|combien|qui|quand|ou|comment|"
                             r"pourquoi|est ce que|que dit|qu est ce que|explique|c est quoi|"
                             r"donne moi|dis moi|il faut|faut il|je dois|peut on|on peut)\b", texte)
    probleme = re.search(r"\b(probleme|souci|ne marche pas|marche pas|ne fonctionne pas|"
                         r"fonctionne pas|bug|erreur|panne|chauffe|bloque|plante|ne demarre pas|"
                         r"ne repond pas|ne communique pas|rien ne s affiche|grille|claque)\b", texte)
    reference = re.search(r"\b(document|pdf|fichier|texte|contrat|rapport|dedans|il dit|"
                          r"elle dit|selon|d apres|datasheet|doc|notice|manuel)\b", texte) or mots[0] == "et"
    question_brute = str(phrase).strip()
    # « ouvre la datasheet du STM32 et dis-moi la frequence max » : ouvrir + repondre.
    if (mots[0] in _VERBES_OUVRIR | {"consulte", "regarde"} and re.search(
            r"\bet (dis|donne|explique|trouve|cherche|regarde)", texte) and _references(texte)):
        return "consulter_documentation", {"question": question_brute}
    if (interrogatif or probleme) and mots[0] not in _VERBES_LIRE | _VERBES_OUVRIR | _VERBES_JOUER:
        if courant:
            from core import recherche_doc as rd
            from core.fichiers_locaux import _cle_cache
            concerne = bool(reference)                # « dans le document... » : forcement lui
            if not concerne:
                try:
                    index = rd.index_pour(_cle_cache(_DOC["chemin"]), _DOC["texte"])
                    concerne = rd.pertinent(index, texte)
                except OSError:
                    concerne = False
            if concerne and not _composants_absents(texte, _DOC["texte"]):
                return "question_document", {"question": question_brute, "fichier": ""}
        if _references(texte) and (probleme or reference or interrogatif):
            return "consulter_documentation", {"question": question_brute}
    if courant and re.fullmatch(r"(lis|continue|reprends) (la )?(suite|lecture)( du (document|pdf|texte))?"
                                r"|continue de lire|lis la suite", " ".join(mots)):
        return "lire_document", {"suite": True}
    if courant and mots[0] in _VERBES_RESUMER and len(mots) <= 3 and not _local(texte, mots, phrase):
        return "resumer_document", {"fichier": ""}             # « resume-le »
    if not _local(texte, mots, phrase):
        return None
    demande = re.sub(r"^\s*(hey\s+)?jarvis[\s,:]*", "", str(phrase).strip(), flags=re.I)
    from core.cad_bibliotheque import chemin_dans_texte
    chemin = chemin_dans_texte(phrase)
    genre = fl.type_de(chemin) if chemin is not None and chemin.is_file() else ""
    ensemble = set(mots)
    if not genre:                                            # d'apres les mots dits
        for g in ("pdf", "word", "texte", "video", "audio", "image"):
            indices = {"pdf": {"pdf"}, "word": {"word", "docx", "doc"}, "texte": {"txt"},
                       "video": {"video", "videos", "film", "films"} | {e.lstrip(".") for e in fl.EXTENSIONS["video"]},
                       "audio": {"audio", "chanson", "musique", "morceau", "enregistrement"}
                       | {e.lstrip(".") for e in fl.EXTENSIONS["audio"]},
                       "image": {"image", "images", "photo", "photos"}
                       | {e.lstrip(".") for e in fl.EXTENSIONS["image"]}}[g]
            if ensemble & indices:
                genre = g
                break
        if not genre and ensemble & {"document", "documents", "rapport", "contrat", "cours"} and (
                mots[0] in _VERBES_LIRE | _VERBES_RESUMER):
            genre = "pdf"
    if not genre and mots[0] in _VERBES_OUVRIR and not fl.dossiers_cites(demande):
        # « ouvre le fichier du moteur » : type et dossier inconnus -> recherche sur le PC
        # (liste si plusieurs), puis ouverture selon le type trouve.
        return "chercher_fichier", {"recherche": demande, "action": "ouvrir"}
    if not genre and mots[0] in _VERBES_JOUER | _VERBES_OUVRIR | _VERBES_LIRE:
        # Type non dit (« joue le fichier reunion ») : on cherche le fichier et son type
        # decide de l'action. Introuvable : l'outil du verbe le dira honnetement.
        types = (("audio", "video") if mots[0] in _VERBES_JOUER
                 else ("pdf", "word", "texte") if mots[0] in _VERBES_LIRE
                 else ("audio", "video", "image", "pdf", "word", "texte"))
        trouve, _ = fl.trouver(demande, types)
        genre = fl.type_de(trouve) if trouve is not None else types[0]
    # « extrais le texte de l'image », « affiche le texte du pdf scanne » : OCR + affichage.
    if genre in ("pdf", "word", "texte", "image", "") and (
            mots[0] in _VERBES_EXTRAIRE or (mots[0] in _VERBES_OUVRIR and "texte" in ensemble)):
        return "extraire_texte", {"fichier": demande}
    if mots[0] in _VERBES_RESUMER or (mots[0] in ("fais", "fait", "donne") and "resume" in ensemble):
        if genre in ("pdf", "word", "texte", "image", ""):
            return "resumer_document", {"fichier": demande}
        return None
    if genre in ("audio", "video") and mots[0] in _VERBES_JOUER | _VERBES_OUVRIR | _VERBES_LIRE:
        return "jouer_fichier_media", {"fichier": demande}
    if genre == "image" and mots[0] in _VERBES_LIRE:          # lire = le TEXTE de l'image (OCR)
        return "lire_document", {"fichier": demande}
    if genre == "image" and mots[0] in _VERBES_OUVRIR:
        return "ouvrir_image", {"fichier": demande}
    if genre in ("pdf", "word", "texte") and mots[0] in _VERBES_LIRE:
        return "lire_document", {"fichier": demande}
    if genre in ("pdf", "word", "texte") and mots[0] in _VERBES_OUVRIR:
        return "ouvrir_document", {"fichier": demande}
    return None
