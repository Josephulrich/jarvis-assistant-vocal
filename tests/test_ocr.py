"""OCR (Tesseract) : images et PDF scannes, installation absente expliquee, rien d'invente.
Les tests « reels » tournent seulement si Tesseract et le francais sont installes."""
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from core import fichiers_locaux as fl
from core import ocr
from tools import fichiers

DISPONIBLE = ocr.disponible()[0] and "fra" in ocr.langues()


def image_texte(chemin, lignes, taille=(1400, 500)):
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new("RGB", taille, "white")
    police = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 34)
    dessin = ImageDraw.Draw(im)
    for i, ligne in enumerate(lignes):
        dessin.text((60, 60 + i * 70), ligne, fill="black", font=police)
    im.save(chemin)
    return im


class InstallationTest(unittest.TestCase):
    def test_tesseract_absent_explique(self):
        with patch.object(ocr, "tesseract_exe", return_value=None):
            ok, raison = ocr.disponible()
            self.assertFalse(ok)
            self.assertIn("winget install --id UB-Mannheim.TesseractOCR", raison)
            self.assertIn("https://github.com/UB-Mannheim/tesseract/wiki", raison)
            with self.assertRaises(ocr.ErreurOCR) as e:
                ocr.lire_image(__file__)
            self.assertIn("pas installe", str(e.exception))

    def test_langues_limitees_a_l_installe(self):
        with patch.object(ocr, "langues_installees", return_value=["eng", "osd"]):
            self.assertEqual(ocr.langues(), "eng")
        with patch.object(ocr, "langues_installees", return_value=["eng", "fra", "osd"]):
            self.assertEqual(ocr.langues(), "fra+eng")


class PDFScanneSansOCRTest(unittest.TestCase):
    def test_echec_clair_si_tesseract_absent(self):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        from PIL import Image
        Image.new("RGB", (600, 800), "white").save(d / "scan.pdf")
        with patch.object(ocr, "tesseract_exe", return_value=None), self.assertRaises(ValueError) as e:
            fl.extraire_texte(d / "scan.pdf")
        self.assertIn("document scanne", str(e.exception))
        self.assertIn("winget install", str(e.exception))


@unittest.skipUnless(DISPONIBLE, "Tesseract + francais non installes")
class OCRReelTest(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)

    def test_image_francais_et_anglais(self):
        image_texte(self.d / "facture.png", ["Facture : 3 moteurs pas à pas", "Montant total : 247,80 €",
                                             "Supply voltage: 3.3 V"])
        r = ocr.lire_image(self.d / "facture.png")
        self.assertIn("moteurs pas à pas", r.texte)
        self.assertIn("247,80", r.texte)
        self.assertIn("Supply voltage", r.texte)
        self.assertGreater(r.confiance, 70)

    def test_pdf_scanne_multipage_assemble(self):
        p1 = image_texte(self.d / "p1.png", ["Attestation de stage chez Robotix"], (1240, 1754))
        p2 = image_texte(self.d / "p2.png", ["Maximum CPU frequency: 168 MHz"], (1240, 1754))
        p1.save(self.d / "scan.pdf", save_all=True, append_images=[p2], resolution=150)
        pages = []
        texte, nb = fl.extraire_texte(self.d / "scan.pdf", lambda i, n: pages.append((i, n)))
        self.assertEqual((nb, pages), (2, [(1, 2), (2, 2)]))
        self.assertLess(texte.index("[page 1]"), texte.index("Robotix"))
        self.assertLess(texte.index("[page 2]"), texte.index("168 MHz"))
        self.assertEqual(fl.DERNIERE_OCR["resultat"].pages_lues, 2)

    def test_rien_d_invente(self):
        from PIL import Image
        Image.new("RGB", (800, 600), (200, 210, 220)).save(self.d / "vide.jpg")
        with self.assertRaises(ocr.ErreurOCR) as e:
            ocr.lire_image(self.d / "vide.jpg")
        self.assertIn("aucun texte", str(e.exception))


class OutilsTest(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.addCleanup(fichiers._DOC.update, dict(fichiers._DOC))
        fichiers._DOC.update(chemin=None, texte="", t=0.0)
        p = patch.object(fl, "dossier_connu", lambda cle: self.d)
        p.start()
        self.addCleanup(p.stop)

    def test_routage(self):
        (self.d / "facture.png").write_bytes(b"x")
        cas = {
            "lis le texte de l'image facture de mes téléchargements": "lire_document",
            "extrais le texte du pdf scanné contrat": "extraire_texte",
            "affiche le texte de l'image facture": "extraire_texte",
            "résume l'image facture de mes documents": "resumer_document",
            "ouvre la photo facture de mes images": "ouvrir_image",          # inchange : l'afficher
        }
        for phrase, outil in cas.items():
            with self.subTest(phrase=phrase):
                self.assertEqual(fichiers.router_fichiers(phrase)[0], outil)

    def test_extraire_enregistre_et_affiche(self):
        resultat = ocr.Resultat("[page 1]\nBonjour le monde", 1, 3, 91.0, 1)
        (self.d / "scan.png").write_bytes(b"x")

        def faux(chemin, progression=None):
            fl.DERNIERE_OCR["resultat"] = resultat
            return resultat.texte, 0
        with patch.object(fl, "extraire_texte", side_effect=faux), \
                patch.object(fichiers, "reglage", create=True), \
                patch("core.config.reglage", lambda c, d=None: str(self.d / "textes") if c == "fichiers.dossier_textes" else d), \
                patch("os.startfile") as ouvrir:
            texte = fichiers.extraire_texte(str(self.d / "scan.png"))
        self.assertIn("Texte reconnu par OCR (3 mots)", texte)
        self.assertEqual((self.d / "textes" / "scan.txt").read_text(encoding="utf-8"), resultat.texte)
        ouvrir.assert_called_once()

    def test_qualite_faible_signalee(self):
        fichiers._DOC.update(ocr=ocr.Resultat("x", 3, 40, 42.0, 2), chemin=self.d / "a.pdf", t=time.time())
        note = fichiers._avertissement_ocr()
        self.assertIn("seulement les 2 premieres pages sur 3", note)
        self.assertIn("qualite faible", note)


if __name__ == "__main__":
    unittest.main()
