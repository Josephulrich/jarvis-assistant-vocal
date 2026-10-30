"""Fichiers locaux : media (mpv.net), images, PDF, Word ; recherche, routage, honnetete."""
import shutil
import tempfile
import time
import unittest
import wave
import zipfile
from pathlib import Path
from unittest.mock import patch

from core import fichiers_locaux as fl
from tools import fichiers, lecteur


def pdf_texte(chemin, pages):
    """PDF minimal ecrit a la main (Helvetica), une ligne de texte par page."""
    objets = [b"<< /Type /Catalog /Pages 2 0 R >>", None,
              b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for t in pages:
        flux = (f"BT /F1 12 Tf 50 750 Td ({t}) Tj ET" if t else "").encode("latin-1")
        objets.append(b"<< /Length %d >>\nstream\n" % len(flux) + flux + b"\nendstream")
        objets.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents %d 0 R "
                      b"/Resources << /Font << /F1 3 0 R >> >> >>" % len(objets))
        kids.append(len(objets))
    objets[1] = (b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % k for k in kids)
                 + b"] /Count %d >>" % len(kids))
    sortie, positions = b"%PDF-1.4\n", []
    for i, o in enumerate(objets, 1):
        positions.append(len(sortie))
        sortie += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(sortie)
    sortie += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objets) + 1)
    sortie += b"".join(b"%010d 00000 n \n" % p for p in positions)
    sortie += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objets) + 1, xref)
    Path(chemin).write_bytes(sortie)


def docx(chemin, corps):
    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    with zipfile.ZipFile(chemin, "w") as z:
        z.writestr("word/document.xml", f'<?xml version="1.0"?><w:document {w}><w:body>{corps}'
                                        "</w:body></w:document>")


class Base(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        for sous in ("Telechargements", "Documents", "Musique", "Videos", "Images", "Bureau",
                     "Documents/Cours"):
            (self.d / sous).mkdir(parents=True)
        dossiers = {"telechargements": "Telechargements", "documents": "Documents",
                    "bureau": "Bureau", "musique": "Musique", "videos": "Videos",
                    "images": "Images"}
        patcher = patch.object(fl, "dossier_connu", lambda cle: self.d / dossiers[cle])
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(fichiers._DOC.update, dict(fichiers._DOC))
        fichiers._DOC.update(chemin=None, texte="", pages=0, position=0, t=0.0)
        # Jamais de vraie fenetre pendant les tests (PDF ouvert a la page dans Brave).
        ouverture = patch.object(fichiers, "ouvrir_a_la_page", return_value=True)
        ouverture.start()
        self.addCleanup(ouverture.stop)
        sans_traduction = patch.object(fichiers, "reglage_doc",
                                       lambda cle, defaut: False if cle == "traduire_mots" else defaut)
        sans_traduction.start()
        self.addCleanup(sans_traduction.stop)


class ExtractionTest(Base):
    def test_pdf_word_texte(self):
        pdf_texte(self.d / "r.pdf", ["Budget total : 4 500 euros.", "Conclusion du stage."])
        texte, pages = fl.extraire_texte(self.d / "r.pdf")
        self.assertEqual(pages, 2)
        self.assertIn("[page 2]\nConclusion du stage.", texte)
        docx(self.d / "c.docx", '<w:p><w:r><w:t xml:space="preserve">Loyer : </w:t></w:r>'
                                '<w:r><w:t>650 euros</w:t></w:r></w:p><w:tbl><w:tr><w:tc><w:p>'
                                '<w:r><w:t>Debut</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r>'
                                '<w:t>1er septembre</w:t></w:r></w:p></w:tc></w:tr></w:tbl>')
        self.assertEqual(fl.extraire_texte(self.d / "c.docx"),
                         ("Loyer : 650 euros\nDebut | 1er septembre", 0))
        (self.d / "n.txt").write_bytes("Note : réunion à 9 h".encode("cp1252"))
        self.assertEqual(fl.extraire_texte(self.d / "n.txt")[0], "Note : réunion à 9 h")

    def test_ce_qui_ne_se_lit_pas_est_dit(self):
        pdf_texte(self.d / "scan.pdf", ["", ""])
        with self.assertRaises(ValueError) as e:
            fl.extraire_texte(self.d / "scan.pdf")
        self.assertIn("scanne", str(e.exception))
        (self.d / "abime.docx").write_bytes(b"pas un zip")
        with self.assertRaises(ValueError) as e:
            fl.extraire_texte(self.d / "abime.docx")
        self.assertIn("illisible", str(e.exception))
        self.assertIn("enregistre-le en .docx", fl.explication(self.d / "vieux.doc"))
        self.assertIn("ne sais pas lire", fl.explication(self.d / "truc.xyz"))

    def test_passages_pertinents(self):
        texte = "\n\n".join(f"[page {i}]\n" + ("Texte sans interet. " * 60) for i in range(1, 9))
        texte += "\n\n[page 9]\nLe loyer mensuel est de 650 euros."
        extraits = fl.passages_pertinents(texte, "quel est le loyer ?", budget=2000)
        self.assertIn("650 euros", extraits)
        self.assertLessEqual(len(extraits), 2100)


class RechercheTest(Base):
    def test_dossier_cite_nom_et_recence(self):
        (self.d / "Videos" / "concert rock.mp4").write_bytes(b"x")
        (self.d / "Videos" / "vacances ete.mkv").write_bytes(b"x")
        (self.d / "Telechargements" / "concert jazz.mp3").write_bytes(b"x")
        chemin, _ = fl.trouver("joue la video concert de mes videos", ("audio", "video"))
        self.assertEqual(chemin.name, "concert rock.mp4")
        chemin, _ = fl.trouver("le concert de mes telechargements", ("audio", "video"))
        self.assertEqual(chemin.name, "concert jazz.mp3")
        chemin, raison = fl.trouver("la video mariage de mes videos", ("video",))
        self.assertIsNone(chemin)
        self.assertIn("« mariage »", raison)

    def test_chemin_direct_et_mauvais_type(self):
        f = self.d / "Images" / "plan.png"
        f.write_bytes(b"x")
        self.assertEqual(fl.trouver(f"ouvre {f}", ("image",)), (f, ""))
        chemin, raison = fl.trouver(f"lis {f}", ("pdf",))
        self.assertIsNone(chemin)
        self.assertIn("image", raison)

    def test_ancien_doc_explique(self):
        (self.d / "Documents" / "vieux rapport.doc").write_bytes(b"x")
        chemin, raison = fl.trouver("lis le rapport de mes documents", ("pdf", "word", "texte"))
        self.assertIsNone(chemin)
        self.assertIn(".doc", raison)


class OutilsTest(Base):
    def test_media_joue_et_verifie_ou_echec_honnete(self):
        f = self.d / "Musique" / "reunion.wav"
        with wave.open(str(f), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000), w.writeframes(b"\0\0" * 800)
        with patch.object(lecteur, "jouer", return_value=(True, "")) as jouer, \
                patch.object(lecteur, "mpvnet_exe", return_value="mpvnet.exe"), \
                patch.object(lecteur, "_hud"), patch.object(fichiers, "console") as console:
            self.assertIn("Je joue reunion", fichiers.jouer_fichier_media("reunion de ma musique"))
        jouer.assert_called_once_with(str(f), "reunion.wav", video=False)
        self.assertIn(str(f), console.call_args_list[0].args[0])
        with patch.object(lecteur, "jouer", return_value=(False, "codec inconnu")), \
                patch.object(lecteur, "mpvnet_exe", return_value="mpvnet.exe"):
            self.assertIn("pas reussi", fichiers.jouer_fichier_media(str(f)))

    def test_image_visionneuse_windows(self):
        f = self.d / "Images" / "schema.png"
        f.write_bytes(b"x")
        with patch("os.startfile") as ouvrir:
            self.assertIn("visionneuse", fichiers.ouvrir_image("le schema de mes images"))
        ouvrir.assert_called_once_with(str(f))

    def test_lecture_par_morceaux_puis_suite(self):
        docx(self.d / "Documents" / "long.docx",
             "".join(f"<w:p><w:r><w:t>Phrase numero {i} du document.</w:t></w:r></w:p>" for i in range(200)))
        debut = fichiers.lire_document("le document long de mes documents")
        self.assertIn("Phrase numero 0", debut)
        self.assertIn("lis la suite", debut)
        suite = fichiers.lire_document(suite=True)
        self.assertNotIn("Phrase numero 0 ", suite)
        self.assertGreater(fichiers._DOC["position"], len(debut) - 200)

    def test_resume_et_question_sur_le_document_courant(self):
        pdf_texte(self.d / "Documents" / "contrat.pdf", ["Le loyer est de 650 euros.", "Preavis : 2 mois."])
        with patch.object(fichiers, "_demander_modele", return_value="Un contrat de location.") as m:
            self.assertIn("Un contrat de location.", fichiers.resumer_document("le pdf contrat"))
            self.assertIn("650 euros", m.call_args.args[1])
        with patch.object(fichiers, "_demander_modele", return_value="Deux mois [page 2].") as m:
            self.assertEqual(fichiers.question_document("et le preavis ?"),
                             "Deux mois page 2. Je t'ouvre la page 2.")
            self.assertIn("Preavis", m.call_args.args[1])
        with patch.object(fichiers, "_demander_modele", side_effect=RuntimeError("hors ligne")):
            self.assertIn("ne repond pas", fichiers.question_document("et le loyer ?"))


class RoutageTest(Base):
    def _route(self, phrase):
        return fichiers.router_fichiers(phrase)

    def test_fichiers_locaux(self):
        (self.d / "Telechargements" / "reunion equipe.wav").write_bytes(b"x")
        (self.d / "Documents" / "rapport.pdf").write_bytes(b"x")
        cas = {
            "joue le fichier reunion equipe de mes téléchargements": "jouer_fichier_media",
            "lance la vidéo vacances de mes vidéos": "jouer_fichier_media",
            "ouvre la photo plage de mes images": "ouvrir_image",
            "lis le pdf rapport de mes documents": "lire_document",
            "ouvre le pdf rapport de mes documents": "ouvrir_document",
            "résume le document rapport de mes documents": "resumer_document",
            "fais-moi un résumé du pdf rapport": "resumer_document",
        }
        for phrase, outil in cas.items():
            with self.subTest(phrase=phrase):
                self.assertEqual(self._route(phrase)[0], outil)

    def test_youtube_et_le_reste_inchanges(self):
        for phrase in ("joue Get Lucky de Daft Punk", "mets la vidéo de Gims", "lance Spotify",
                       "quelle heure est-il", "ouvre la fenêtre", "monte le son"):
            with self.subTest(phrase=phrase), patch.object(lecteur, "actif", return_value=False):
                self.assertIsNone(self._route(phrase))

    def test_lecteur_actif_volume_et_stop(self):
        with patch.object(lecteur, "actif", return_value=True):
            self.assertEqual(self._route("monte le son"), ("controler_media", {"action": "monter"}))
            self.assertEqual(self._route("baisse le volume"), ("controler_media", {"action": "baisser"}))
            self.assertEqual(self._route("stop"), ("controler_media", {"action": "stop"}))
            self.assertEqual(self._route("arrête la vidéo"), ("controler_media", {"action": "stop"}))
            self.assertIsNone(self._route("mets pause"))                 # reste au routeur media

    def test_suivi_du_document_courant(self):
        fichiers._DOC.update(chemin=self.d / "x.pdf", texte="abc", t=time.time())
        self.assertEqual(self._route("lis la suite"), ("lire_document", {"suite": True}))
        self.assertEqual(self._route("dans le document, quel est le loyer ?"),
                         ("question_document", {"question": "dans le document, quel est le loyer ?",
                                                "fichier": ""}))
        self.assertEqual(self._route("résume-le")[0], "resumer_document")
        fichiers._DOC["t"] = time.time() - fichiers.DELAI_DOC - 1
        self.assertIsNone(self._route("dans le document, quel est le loyer ?"))


class VolumeLecteurTest(unittest.TestCase):
    def test_monter_baisser_dans_mpv(self):
        commandes = []
        with patch.object(lecteur, "actif", return_value=True), \
                patch.object(lecteur, "ipc", side_effect=lambda c, *a: commandes.append(c)), \
                patch.object(lecteur, "propriete", side_effect=lambda n: 80.0 if n == "volume" else "x"):
            self.assertEqual(lecteur.commande_transport("monter"), "Volume du lecteur a 80 pour cent.")
            lecteur.commande_transport("baisser")
        self.assertEqual(commandes, [["add", "volume", 10], ["add", "volume", -10]])


if __name__ == "__main__":
    unittest.main()
