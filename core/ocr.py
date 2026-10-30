"""Reconnaissance de texte (OCR) : images et PDF scannes, avec Tesseract (local, gratuit).

    disponible()           -> (True, "") ou (False, explication + installation)
    lire_image(chemin)     -> Resultat(texte, pages=1, mots, confiance)
    lire_pdf(chemin)       -> Resultat (chaque page rendue en image par pypdfium2, puis OCR)

Langues : francais + anglais (« fra+eng ») : documents en francais, datasheets en anglais.
Les modeles de langue sont dans donnees/tessdata/ (fra, eng, osd ; jamais versionne) ;
sinon ceux de l'installation de Tesseract. Rien n'est invente : moins de quelques mots
reconnus -> ErreurOCR « aucun texte reconnu ».

Installation (Windows) : winget install --id UB-Mannheim.TesseractOCR
(https://github.com/UB-Mannheim/tesseract/wiki), puis pytesseract et pypdfium2 (uv).
"""
import logging
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from core.config import reglage

LOG = logging.getLogger("jarvis.ocr")

RACINE = Path(__file__).resolve().parent.parent
TESSDATA_PROJET = RACINE / "donnees" / "tessdata"
EMPLACEMENTS = (r"%ProgramFiles%\Tesseract-OCR\tesseract.exe",
                r"%ProgramFiles(x86)%\Tesseract-OCR\tesseract.exe",
                r"%LocalAppData%\Programs\Tesseract-OCR\tesseract.exe",
                r"%LocalAppData%\Tesseract-OCR\tesseract.exe")
INSTALLATION = ("Pour l'installer sous Windows : winget install --id UB-Mannheim.TesseractOCR "
                "(ou l'installateur sur https://github.com/UB-Mannheim/tesseract/wiki), puis "
                "relance Jarvis.")
MOTS_MIN = 3                       # en dessous : « aucun texte reconnu »


class ErreurOCR(Exception):
    """Echec reel de l'OCR, avec un message a dire tel quel."""


@dataclass
class Resultat:
    texte: str
    pages: int
    mots: int
    confiance: float               # moyenne Tesseract (0 a 100) des mots reconnus
    pages_lues: int = 0


# ------------------------------------------------------------------ installation

def tesseract_exe():
    """Chemin de tesseract.exe (reglage ocr.tesseract, PATH, emplacements standards)."""
    candidats = [str(reglage("ocr.tesseract", "") or ""), shutil.which("tesseract") or ""]
    candidats += [os.path.expandvars(p) for p in EMPLACEMENTS]
    return next((c for c in candidats if c and "%" not in c and Path(c).is_file()), None)


def dossier_langues():
    """Dossier des modeles de langue : reglage, sinon donnees/tessdata, sinon None
    (celui de l'installation)."""
    regle = str(reglage("ocr.tessdata", "") or "").strip()
    if regle:
        return Path(regle)
    if any(TESSDATA_PROJET.glob("*.traineddata")):
        return TESSDATA_PROJET
    return None


def langues_installees():
    dossier = dossier_langues()
    if dossier is None:
        exe = tesseract_exe()
        dossier = Path(exe).parent / "tessdata" if exe else None
    return sorted(p.stem for p in dossier.glob("*.traineddata")) if dossier and dossier.is_dir() else []


def langues():
    """« fra+eng » (reglage ocr.langues), limite a ce qui est installe."""
    voulues = [l for l in str(reglage("ocr.langues", "fra+eng") or "fra+eng").split("+") if l]
    presentes = langues_installees()
    gardees = [l for l in voulues if l in presentes]
    return "+".join(gardees) or ("eng" if "eng" in presentes else "")


def disponible():
    """(True, "") si l'OCR peut tourner, sinon (False, explication claire)."""
    try:
        import pytesseract  # noqa: F401
    except ImportError:
        return False, ("La bibliotheque pytesseract n'est pas installee : uv add pytesseract. "
                       + INSTALLATION)
    if tesseract_exe() is None:
        return False, "Tesseract n'est pas installe sur ce PC. " + INSTALLATION
    if not langues():
        return False, ("Tesseract est installe mais aucune langue n'est disponible. Ajoute "
                       "fra.traineddata et eng.traineddata dans donnees/tessdata.")
    return True, ""


def _pytesseract():
    ok, raison = disponible()
    if not ok:
        raise ErreurOCR(raison)
    import pytesseract
    pytesseract.pytesseract.tesseract_cmd = tesseract_exe()
    return pytesseract


def _config():
    # Le dossier des langues passe par TESSDATA_PREFIX (herite par tesseract.exe) : sous
    # Windows, pytesseract garde les guillemets de --tessdata-dir "..." dans le chemin.
    dossier = dossier_langues()
    if dossier is not None:
        os.environ["TESSDATA_PREFIX"] = str(dossier)
    return "--oem 1 --psm 3"


# ------------------------------------------------------------------ OCR

def _preparer(image):
    """Niveaux de gris, et agrandissement des petites images (Tesseract lit mal le texte
    de moins d'une vingtaine de pixels de haut)."""
    from PIL import ImageOps
    image = ImageOps.exif_transpose(image)
    if image.mode not in ("L", "RGB"):
        image = image.convert("RGB")
    image = ImageOps.grayscale(image)
    if image.width < 1500:
        facteur = min(3.0, 1800 / max(1, image.width))
        image = image.resize((int(image.width * facteur), int(image.height * facteur)))
    return ImageOps.autocontrast(image)


def _ocr(image):
    """(texte, mots, confiance moyenne) d'une image PIL."""
    pytesseract = _pytesseract()
    image = _preparer(image)
    try:
        donnees = pytesseract.image_to_data(image, lang=langues(), config=_config(),
                                            output_type=pytesseract.Output.DICT)
        texte = pytesseract.image_to_string(image, lang=langues(), config=_config())
    except pytesseract.TesseractNotFoundError:
        raise ErreurOCR("Tesseract n'est pas installe sur ce PC. " + INSTALLATION) from None
    except pytesseract.TesseractError as e:
        raise ErreurOCR(f"Tesseract a echoue : {str(e)[:200]}") from None
    confiances = [float(c) for c, mot in zip(donnees["conf"], donnees["text"])
                  if str(mot).strip() and float(c) >= 0]
    mots = len(confiances)
    return texte.strip(), mots, (sum(confiances) / mots if mots else 0.0)


def lire_image(chemin):
    """OCR d'une image (png, jpg, tiff, bmp, webp...)."""
    from PIL import Image, UnidentifiedImageError
    _pytesseract()                                       # Tesseract absent : on le dit d'abord
    try:
        with Image.open(chemin) as image:
            image.load()
            texte, mots, confiance = _ocr(image)
    except (UnidentifiedImageError, OSError) as e:
        raise ErreurOCR(f"Image illisible : {Path(chemin).name} ({str(e)[:120]}).") from None
    if mots < MOTS_MIN:
        raise ErreurOCR(f"Je n'ai reconnu aucun texte dans {Path(chemin).name}.")
    return Resultat(texte, 1, mots, confiance, 1)


def lire_pdf(chemin, progression=None):
    """OCR d'un PDF scanne : chaque page est rendue en image (300 ppp) puis lue."""
    try:
        import pypdfium2 as pdfium
    except ImportError:
        raise ErreurOCR("pypdfium2 n'est pas installe (uv add pypdfium2) : je ne peux pas "
                        "convertir les pages du PDF en images.") from None
    _pytesseract()                                       # Tesseract absent : on le dit tout de suite
    try:
        document = pdfium.PdfDocument(str(chemin))
    except Exception as e:
        raise ErreurOCR(f"PDF illisible : {Path(chemin).name} ({str(e)[:120]}).") from None
    try:
        total = len(document)
        limite = max(1, int(reglage("ocr.pages_max", 30) or 30))
        dpi = int(reglage("ocr.dpi", 300) or 300)
        morceaux, mots_total, poids = [], 0, 0.0
        for i in range(min(total, limite)):
            if progression:
                progression(i + 1, min(total, limite))
            page = document[i]
            image = page.render(scale=dpi / 72).to_pil()
            texte, mots, confiance = _ocr(image)
            page.close()
            if mots:
                morceaux.append(f"[page {i + 1}]\n{texte}")
                mots_total += mots
                poids += confiance * mots
    finally:
        document.close()
    if mots_total < MOTS_MIN:
        raise ErreurOCR(f"Je n'ai reconnu aucun texte dans {Path(chemin).name} "
                        f"({min(total, limite)} page(s) analysee(s)).")
    resultat = Resultat("\n\n".join(morceaux), total, mots_total, poids / mots_total,
                        min(total, limite))
    LOG.info("ocr: %s, %d/%d pages, %d mots, confiance %.0f", Path(chemin).name,
             resultat.pages_lues, total, mots_total, resultat.confiance)
    return resultat
