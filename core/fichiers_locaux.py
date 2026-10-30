"""Fichiers locaux : trouver un fichier de l'ordinateur et en extraire le texte.

  trouver(demande, types)  -> (Path, "") ou (None, explication honnete)
  type_de(chemin)          -> "audio" | "video" | "image" | "pdf" | "word" | "texte" | ""
  extraire_texte(chemin)   -> (texte avec reperes « [page N] », nb de pages)

La demande est un chemin (« C:\\\\Cours\\\\rapport.pdf ») ou une description
(« le pdf rapport de stage de mes documents ») : le dossier cite (Telechargements,
Documents, Bureau, Musique, Videos, Images, « mon dossier Cours ») est fouille, et le
fichier dont le nom contient le plus de mots dits gagne (a egalite : le plus recent).
Rien n'est installe : pypdf (deja la) pour les PDF, la bibliotheque standard pour Word.
"""
import logging
import os
import re
import time
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from core.util import sans_accents

EXTENSIONS = {
    "audio": (".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".oga", ".opus", ".wma",
              ".aiff", ".aif", ".alac", ".ape", ".mka"),
    "video": (".mp4", ".mkv", ".avi", ".mov", ".wmv", ".webm", ".m4v", ".flv", ".mpg",
              ".mpeg", ".ts", ".m2ts", ".3gp", ".ogv", ".y4m"),
    "image": (".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".tif", ".tiff", ".ico",
              ".heic", ".svg", ".jfif"),
    "pdf": (".pdf",),
    "word": (".docx", ".docm", ".dotx"),
    "texte": (".txt", ".md", ".csv", ".log", ".rtf"),
}
# Formats reconnus mais pas lisibles sans nouvel outil : on le dit clairement.
NON_LISIBLES = {
    ".doc": "l'ancien format Word .doc n'est pas lisible sans Word : ouvre-le et "
            "enregistre-le en .docx",
    ".odt": "le format OpenDocument .odt n'est pas encore lu : enregistre-le en .docx ou en PDF",
    ".xls": "les tableurs ne sont pas encore lus", ".xlsx": "les tableurs ne sont pas encore lus",
    ".pptx": "les presentations PowerPoint ne sont pas encore lues",
    ".ppt": "les presentations PowerPoint ne sont pas encore lues",
    ".pages": "le format Pages d'Apple n'est pas lisible ici",
}

# Dossiers connus de Windows (meme deplaces, ex. sur OneDrive) : mots -> FOLDERID.
DOSSIERS_CONNUS = {
    "telechargements": "374DE290-123F-4565-9164-39C4925E467B",
    "documents": "FDD39AD0-238F-46AF-ADB4-6C85480369C7",
    "bureau": "B4BFCC3A-DB2C-424C-B029-7FE99A87C641",
    "musique": "4BD8D571-6D19-48D3-BE97-422220080E43",
    "videos": "18989B1D-99B5-455B-841C-AB7C74E4DDFC",
    "images": "33E28130-4E1E-4676-835A-98395C3BC3BB",
}
_ALIAS_DOSSIERS = {
    "telechargement": "telechargements", "telechargements": "telechargements",
    "downloads": "telechargements", "download": "telechargements",
    "documents": "documents", "document": None,      # « le document » n'est pas un dossier
    "bureau": "bureau", "desktop": "bureau",
    "musiques": "musique", "musique": "musique", "music": "musique",
    "videos": "videos", "video": None, "images": "images", "photos": "images",
    "pictures": "images",
}
_REPLI_HOME = {"telechargements": "Downloads", "documents": "Documents", "bureau": "Desktop",
               "musique": "Music", "videos": "Videos", "images": "Pictures"}
# Ou chercher par defaut, selon le type demande.
DOSSIERS_PAR_TYPE = {
    "audio": ("musique", "telechargements", "bureau", "documents"),
    "video": ("videos", "telechargements", "bureau", "documents"),
    "image": ("images", "telechargements", "bureau", "documents"),
    "pdf": ("documents", "telechargements", "bureau"),
    "word": ("documents", "telechargements", "bureau"),
    "texte": ("documents", "telechargements", "bureau"),
}
# Mots qui ne nomment pas le fichier (verbes, articles, types, dossiers).
_VIDES = {
    "le", "la", "les", "l", "un", "une", "des", "du", "de", "d", "mon", "ma", "mes", "ton",
    "ta", "tes", "ce", "cet", "cette", "dans", "sur", "en", "a", "au", "aux", "et", "pour",
    "moi", "me", "m", "j", "je", "ai", "que", "qui", "il", "est", "tu", "peux", "stp",
    "jarvis", "hey", "fichier", "fichiers", "dossier", "repertoire", "ordinateur", "pc",
    "local", "locale", "joue", "jouer", "lis", "lire", "lit", "ouvre", "ouvrir", "affiche",
    "afficher", "montre", "montrer", "lance", "lancer", "mets", "met", "ecoute", "ecouter",
    "regarde", "regarder", "resume", "resumer", "contenu", "qui", "s", "appelle",
    "intitule", "nomme", "nom", "telecharge", "telechargee", "recent", "dernier", "derniere",
    "audio", "son", "musique", "chanson", "morceau", "video", "film", "image", "photo",
    "pdf", "word", "docx", "doc", "document", "texte", "txt", "plait", "veux", "voudrais",
    "aimerais", "fais", "fait", "un", "resume", "synthese", "visionneuse", "windows",
} | {e.lstrip(".") for exts in EXTENSIONS.values() for e in exts} | set(_ALIAS_DOSSIERS)
_IGNORES = {"appdata", "node_modules", ".git", "$recycle.bin", "windows", "program files",
            "program files (x86)", ".venv", "__pycache__", ".cache"}
PROFONDEUR = 4
MAX_FICHIERS = 30000


# ------------------------------------------------------------------ types

def type_de(chemin):
    ext = Path(chemin).suffix.lower()
    return next((t for t, exts in EXTENSIONS.items() if ext in exts), "")


def explication(chemin):
    """Pourquoi ce fichier n'est pas lisible, ou ""."""
    ext = Path(chemin).suffix.lower()
    if ext in NON_LISIBLES:
        return f"{Path(chemin).name} : {NON_LISIBLES[ext]}."
    if not type_de(chemin):
        return (f"{Path(chemin).name} : je ne sais pas lire ce type de fichier ({ext or 'sans '
                'extension'}). Je lis l'audio, la video, les images, les PDF, Word (.docx) et "
                "le texte.")
    return ""


# ------------------------------------------------------------------ dossiers

def _norm(texte):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", sans_accents(str(texte).lower())).split())


def dossier_connu(cle):
    """Chemin reel d'un dossier connu (Telechargements, Documents...)."""
    try:
        import ctypes
        import uuid
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [("d1", wintypes.DWORD), ("d2", wintypes.WORD),
                        ("d3", wintypes.WORD), ("d4", ctypes.c_ubyte * 8)]
        u = uuid.UUID(DOSSIERS_CONNUS[cle])
        guid = GUID(u.time_low, u.time_mid, u.time_hi_version,
                    (ctypes.c_ubyte * 8).from_buffer_copy(u.bytes[8:]))
        brut = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None,
                                                      ctypes.byref(brut)) == 0:
            chemin = Path(brut.value)
            ctypes.windll.ole32.CoTaskMemFree(brut)
            return chemin
    except Exception:
        pass
    return Path.home() / _REPLI_HOME[cle]


def _dossier_nomme(nom):
    """« mon dossier Cours » : un dossier de ce nom, a n'importe quelle profondeur des
    dossiers prioritaires (core/recherche_fichiers.py), sinon dans le profil."""
    try:
        from core.recherche_fichiers import trouver_dossier
        trouve = trouver_dossier(nom)
        if trouve is not None:
            return trouve
    except Exception:
        pass
    cible = _norm(nom)
    if not cible:
        return None
    racines = [dossier_connu(c) for c in ("documents", "bureau", "telechargements")] + [Path.home()]
    for racine in racines:
        for motif in ("*", "*/*"):
            try:
                for d in racine.glob(motif):
                    if d.is_dir() and _norm(d.name) == cible:
                        return d
            except OSError:
                continue
    return None


def dossiers_cites(demande):
    """Dossiers nommes dans la demande (« de mes telechargements », « mon dossier Cours »)."""
    texte = _norm(demande)
    trouves = []
    m = re.search(r"\b(?:dossier|repertoire)\s+(?:de\s+|des\s+|du\s+)?([a-z0-9][a-z0-9 ]{0,40}?)"
                  r"(?=\s+(?:et|qui|que|sur|dans|pour|avec)\b|$)", texte)
    if m:
        nom = m.group(1).strip()
        cle = _ALIAS_DOSSIERS.get(nom)
        d = dossier_connu(cle) if cle else _dossier_nomme(nom)
        if d is not None:
            trouves.append(d)
    for mot in texte.split():
        cle = _ALIAS_DOSSIERS.get(mot)
        if cle and re.search(rf"\b(?:mes|mon|ma|les|le|du|dans|sur|de)\s+{mot}\b", texte):
            d = dossier_connu(cle)
            if d not in trouves:
                trouves.append(d)
    return trouves


# ------------------------------------------------------------------ recherche

def _fichiers(dossier, extensions):
    """Fichiers du dossier (PROFONDEUR niveaux) ayant une des extensions."""
    racine = Path(dossier)
    base = len(racine.parts)
    vus = 0
    for chemin, sous, noms in os.walk(racine):
        p = Path(chemin)
        if len(p.parts) - base >= PROFONDEUR:
            sous[:] = []
        sous[:] = [s for s in sous if s.lower() not in _IGNORES and not s.startswith(".")]
        for n in noms:
            vus += 1
            if vus > MAX_FICHIERS:
                return
            if n.lower().endswith(extensions):
                yield p / n


def mots_du_nom(demande):
    return [m for m in _norm(demande).split() if m not in _VIDES and len(m) > 1]


def _score(chemin, mots):
    nom = _norm(chemin.stem).split()
    total = 0
    for m in mots:
        if m in nom:
            total += 2
        elif len(m) >= 4 and any(n.startswith(m[:5]) or m.startswith(n[:5]) for n in nom if len(n) >= 4):
            total += 1                                   # pluriel, conjugaison, abreviation
    return total


def trouver(demande, types):
    """Le fichier demande, parmi les `types` voulus. Renvoie (Path, "") ou (None, raison)."""
    from core.cad_bibliotheque import chemin_dans_texte
    extensions = tuple(e for t in types for e in EXTENSIONS[t])
    if set(types) & {"pdf", "word", "texte"}:       # un .doc trouve sera explique, pas ignore
        extensions += tuple(NON_LISIBLES)
    chemin = chemin_dans_texte(demande)
    if chemin is None and demande and Path(str(demande).strip().strip('"')).exists():
        chemin = Path(str(demande).strip().strip('"'))
    if chemin is not None and chemin.is_file():
        raison = explication(chemin)
        if raison:
            return None, raison
        if type_de(chemin) not in types:
            return None, (f"{chemin.name} est un fichier {type_de(chemin)}, pas "
                          f"{' ou '.join(types)}.")
        return chemin, ""
    dossiers = [chemin] if chemin is not None and chemin.is_dir() else dossiers_cites(demande)
    if not dossiers:
        dossiers = [dossier_connu(c) for c in DOSSIERS_PAR_TYPE[types[0]]]
    dossiers = [d for d in dict.fromkeys(dossiers) if d.is_dir()]
    mots = mots_du_nom(demande)
    candidats = []
    for d in dossiers:
        candidats += list(_fichiers(d, extensions))
    lieux = ", ".join(d.name for d in dossiers) or "tes dossiers"
    quoi = " ou ".join(types)
    if not candidats and mots and not dossiers_cites(demande):
        from core import recherche_fichiers
        candidats = [t.chemin for t in recherche_fichiers.chercher(demande, extensions).fichiers
                     if not t.dossier]
        lieux = "tes dossiers"
    if not candidats:
        return None, f"Je ne trouve aucun fichier {quoi} dans {lieux}."
    def recence(f):
        try:
            return f.stat().st_mtime
        except OSError:
            return 0
    if mots and not dossiers_cites(demande) and not any(_score(f, mots) for f in candidats):
        from core import recherche_fichiers
        large = [t.chemin for t in recherche_fichiers.chercher(demande, extensions).fichiers
                 if not t.dossier]
        if large:
            candidats, lieux = large, "tes dossiers"
    lisibles = [f for f in candidats if not explication(f)]
    if not mots:
        if not lisibles:
            return None, explication(max(candidats, key=recence))
        return max(lisibles, key=recence), ""
    meilleur = max(candidats, key=lambda f: (_score(f, mots), not explication(f), recence(f)))
    if _score(meilleur, mots) == 0:
        return None, (f"Je ne trouve pas de fichier {quoi} dont le nom contient « "
                      f"{' '.join(mots)} » dans {lieux}.")
    if explication(meilleur):
        return None, explication(meilleur)
    return meilleur, ""


# ------------------------------------------------------------------ texte

def _texte_pdf(chemin):
    from pypdf import PdfReader
    try:
        lecteur = PdfReader(str(chemin))
        if lecteur.is_encrypted and not lecteur.decrypt(""):
            raise ValueError("ce PDF est protege par un mot de passe")
    except ValueError:
        raise
    except Exception as e:
        raise ValueError(f"PDF illisible ({str(e)[:120]})") from None
    pages = []
    for i, page in enumerate(lecteur.pages, 1):
        try:
            contenu = page.extract_text() or ""
        except Exception:
            contenu = ""
        contenu = re.sub(r"[ \t]+", " ", contenu)
        contenu = re.sub(r"\n[ \t]*(?=\n)", "", contenu)        # lignes vides (mise en page)
        contenu = re.sub(r"\n{2,}", "\n", contenu).strip()
        if contenu:
            pages.append(f"[page {i}]\n{contenu}")
    nb = len(lecteur.pages)
    texte = "\n\n".join(pages)
    if len(re.sub(r"\W", "", texte.replace("[page", ""))) < 30 * max(1, nb) * 0.2:
        raise PDFScanne("ce PDF ne contient pas de texte : c'est un document scanne (images)")
    return texte, nb


class PDFScanne(ValueError):
    """PDF sans couche texte : il faut l'OCR."""


# Derniere extraction faite par OCR (core/ocr.py) : pour l'annoncer et l'afficher.
DERNIERE_OCR = {"resultat": None}


_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _texte_word(chemin):
    """Paragraphes et tableaux d'un .docx (XML du document, bibliotheque standard)."""
    try:
        with zipfile.ZipFile(chemin) as z:
            racine = ElementTree.fromstring(z.read("word/document.xml"))
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError) as e:
        raise ValueError(f"fichier Word illisible ({str(e)[:120]})") from None
    lignes = []
    corps = racine.find(f"{_W}body")
    for bloc in (corps if corps is not None else []):
        if bloc.tag == f"{_W}p":
            lignes.append(_paragraphe(bloc))
        elif bloc.tag == f"{_W}tbl":
            for rangee in bloc.iter(f"{_W}tr"):
                cellules = [" ".join(_paragraphe(p) for p in c.iter(f"{_W}p")).strip()
                            for c in rangee.iter(f"{_W}tc")]
                lignes.append(" | ".join(cellules))
    texte = "\n".join(l for l in lignes if l.strip())
    if not texte.strip():
        raise ValueError("ce document Word ne contient pas de texte")
    return texte, 0


def _paragraphe(p):
    morceaux = []
    for e in p.iter():
        if e.tag == f"{_W}t" and e.text:
            morceaux.append(e.text)
        elif e.tag == f"{_W}tab":
            morceaux.append("\t")
        elif e.tag in (f"{_W}br", f"{_W}cr"):
            morceaux.append("\n")
    return "".join(morceaux)


def _texte_brut(chemin):
    donnees = Path(chemin).read_bytes()
    for codage in ("utf-8", "cp1252", "latin-1"):
        try:
            texte = donnees.decode(codage)
            break
        except UnicodeDecodeError:
            continue
    if Path(chemin).suffix.lower() == ".rtf":           # retire la mise en forme RTF
        texte = re.sub(r"\\[a-z]+-?\d* ?|[{}]", "", texte)
    return texte, 0


logging.getLogger("pypdf").setLevel(logging.ERROR)     # avertissements de polices inutiles
_CACHE = {}                                              # (chemin, date, taille) -> (texte, pages, ocr)
CACHE_DISQUE = Path(__file__).resolve().parent.parent / "donnees" / "cache_textes"


def _cle_cache(chemin):
    infos = Path(chemin).stat()
    return (str(Path(chemin).resolve()).lower(), int(infos.st_mtime), infos.st_size)


def extraire_texte(chemin, progression=None):
    """Comme _extraire_texte, avec cache : un gros PDF (datasheet de 200 pages, manuel de
    1 700 pages) n'est lu qu'une fois ; le texte est aussi garde sur disque
    (donnees/cache_textes, jamais versionne) tant que le fichier ne change pas."""
    import hashlib
    import json
    cle = _cle_cache(chemin)
    if cle in _CACHE:
        texte, pages, ocr_resultat = _CACHE[cle]
        DERNIERE_OCR["resultat"] = ocr_resultat
        return texte, pages
    fichier = CACHE_DISQUE / (hashlib.sha1(repr(cle).encode()).hexdigest() + ".json")
    try:
        donnees = json.loads(fichier.read_text(encoding="utf-8"))
        texte, pages = donnees["texte"], donnees["pages"]
        DERNIERE_OCR["resultat"] = None
        if donnees.get("ocr"):
            from core.ocr import Resultat
            DERNIERE_OCR["resultat"] = Resultat(texte, **donnees["ocr"])
    except (OSError, ValueError, KeyError, TypeError):
        texte, pages = _extraire_texte(chemin, progression)
        ocr_resultat = DERNIERE_OCR["resultat"]
        if len(texte) > 20000 or ocr_resultat:            # seulement ce qui est long a refaire
            try:
                CACHE_DISQUE.mkdir(parents=True, exist_ok=True)
                fichier.write_text(json.dumps({"texte": texte, "pages": pages, "ocr": (
                    {"pages": ocr_resultat.pages, "mots": ocr_resultat.mots,
                     "confiance": ocr_resultat.confiance, "pages_lues": ocr_resultat.pages_lues}
                    if ocr_resultat else None)}, ensure_ascii=False), encoding="utf-8")
            except OSError:
                pass
    if len(_CACHE) > 6:
        _CACHE.clear()
    _CACHE[cle] = (texte, pages, DERNIERE_OCR["resultat"])
    return texte, pages


def _extraire_texte(chemin, progression=None):
    """(texte, nombre de pages ou 0). Leve ValueError avec une raison claire.
    PDF scanne et image : reconnaissance de texte (OCR, Tesseract) ; DERNIERE_OCR dit
    alors combien de mots et avec quelle confiance."""
    from core import ocr
    DERNIERE_OCR["resultat"] = None
    genre = type_de(chemin)
    if genre == "pdf":
        try:
            return _texte_pdf(chemin)
        except PDFScanne as e:
            try:
                resultat = ocr.lire_pdf(chemin, progression)
            except ocr.ErreurOCR as erreur:
                raise ValueError(f"{e}, et la reconnaissance de texte a echoue : {erreur}") from None
            DERNIERE_OCR["resultat"] = resultat
            return resultat.texte, resultat.pages
    if genre == "image":
        try:
            resultat = ocr.lire_image(chemin)
        except ocr.ErreurOCR as erreur:
            raise ValueError(str(erreur)) from None
        DERNIERE_OCR["resultat"] = resultat
        return resultat.texte, 0
    if genre == "word":
        return _texte_word(chemin)
    if genre == "texte":
        return _texte_brut(chemin)
    raise ValueError(explication(chemin) or f"{Path(chemin).name} n'est pas un document texte")


# ------------------------------------------------------------------ morceaux

def decouper(texte, taille=1500, recouvrement=200):
    """Morceaux de ~taille caracteres, coupes en fin de phrase si possible."""
    morceaux, debut = [], 0
    while debut < len(texte):
        fin = min(len(texte), debut + taille)
        if fin < len(texte):
            coupe = max(texte.rfind(". ", debut, fin), texte.rfind("\n", debut, fin))
            if coupe > debut + taille // 2:
                fin = coupe + 1
        morceaux.append(texte[debut:fin].strip())
        if fin >= len(texte):
            break
        debut = max(fin - recouvrement, debut + 1)
    return [m for m in morceaux if m]


def passages_pertinents(texte, question, budget=9000):
    """Morceaux du texte qui partagent le plus de mots avec la question, dans l'ordre
    du document, dans la limite de `budget` caracteres."""
    mots = {m for m in _norm(question).split() if len(m) > 3 or m.isdigit()} - _VIDES
    morceaux = decouper(texte)
    if not mots or sum(len(m) for m in morceaux) <= budget:
        return "\n\n".join(morceaux)[:budget]
    notes = []
    for i, m in enumerate(morceaux):
        contenu = set(_norm(m).split())
        notes.append((sum(1 for mot in mots if mot in contenu
                          or any(c.startswith(mot[:5]) for c in contenu if len(mot) >= 5)), i))
    garde, total = [], 0
    for note, i in sorted(notes, key=lambda n: (-n[0], n[1])):
        if note == 0 and garde:
            break
        if total + len(morceaux[i]) > budget:
            continue
        garde.append(i)
        total += len(morceaux[i])
    return "\n\n[...]\n\n".join(morceaux[i] for i in sorted(garde))


def recent(t, delai):
    return bool(t) and time.time() - t < delai
