"""Consulter une documentation : passages (page + section), mots-cles bilingues, document
courant, datasheet trouvee sur le PC, page ouverte, routage. Modele de langage simule."""
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from core import fichiers_locaux as fl
from core import recherche_doc as rd
from tools import fichiers, recherche

DATASHEET = """[page 1]
STM32F407xx datasheet
Contents
2.2.23 Universal synchronous/asynchronous receiver transmitters . . . . . . . . . . 34
5.2 Absolute maximum ratings . . . . . . . . . . . . . . . . . . . . . . . . . . 78
3 Pinouts and pin description . . . . . . . . . . . . . . . . . . . . . . . . . 45

[page 34]
2.2.23 Universal synchronous/asynchronous receiver transmitters (USART)
The devices embed four USARTs and two UARTs. USART1 and USART6 are clocked by APB2.

[page 62]
3 Pinouts and pin description
Table 9. Alternate function mapping
PA2 TIM2_CH3 TIM5_CH3 TIM9_CH1 USART2_TX ETH_MDIO EVENTOUT
PA3 TIM2_CH4 TIM5_CH4 TIM9_CH2 USART2_RX OTG_HS_ULPI_D0 EVENTOUT
64 A1 10 ball definitions continued

[page 78]
5.2 Absolute maximum ratings
Table 11. Voltage characteristics
VDD-VSS External main supply voltage (including VDDA, VDD) min -0.3 max 4.0 V
"""


class DecoupageTest(unittest.TestCase):
    def test_pages_sections_et_sommaire(self):
        index = rd.Index(DATASHEET)
        pages = {p.page: p.section for p in index.passages}
        self.assertEqual(pages[62], "3 Pinouts and pin description")         # pas « 64 A1 10 »
        self.assertEqual(pages[78], "5.2 Absolute maximum ratings")
        self.assertTrue(index.sommaire[0])                                  # la table des matieres
        self.assertTrue(rd._est_titre("5.3.1", "General operating conditions", "5.3.1 General operating conditions"))
        self.assertFalse(rd._est_titre("1.7", "V ≤ VDD ≤ 3.6 V", "1.7 V ≤ VDD ≤ 3.6 V"))

    def test_question_francaise_document_anglais(self):
        index = rd.Index(DATASHEET)
        question = "quelle est la tension d'alimentation maximale ?"
        meilleur = index.passages_pour(rd.mots_cles(question), question=question)[0]
        self.assertEqual((meilleur.page, meilleur.section), (78, "5.2 Absolute maximum ratings"))
        self.assertEqual(meilleur.ou, "page 78, section 5.2 Absolute maximum ratings")

    def test_reference_technique_et_paire(self):
        index = rd.Index(DATASHEET)
        question = "sur quelles broches est USART2 TX ?"
        self.assertEqual(index.passages_pour(rd.mots_cles(question), question=question)[0].page, 62)

    def test_references_inventees_ecartees(self):
        modele = lambda systeme, question: "USART2, alternate function, PA10, PA11, pinout"   # noqa: E731
        mots = rd.mots_cles("quelles broches pour USART2 ?", modele)
        self.assertIn("alternate", mots)
        self.assertIn("usart2", mots)
        self.assertNotIn("pa10", mots)

    def test_hors_sujet(self):
        index = rd.Index(DATASHEET)
        self.assertTrue(rd.pertinent(index, "quelle est la tension maximale ?"))
        self.assertFalse(rd.pertinent(index, "quelle heure est-il ?"))


class OutilsTest(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.addCleanup(fichiers._DOC.update, dict(fichiers._DOC))
        self.addCleanup(recherche._WEB.update, dict(recherche._WEB))
        self.doc = self.d / "stm32f407vg datasheet.txt"
        self.doc.write_text(DATASHEET, encoding="utf-8")
        for p in (patch.object(fichiers, "ouvrir_a_la_page", return_value=True),
                  patch("os.startfile"),
                  patch.object(fichiers, "reglage_doc", lambda cle, defaut: False if cle == "traduire_mots" else defaut)):
            p.start()
            self.addCleanup(p.stop)

    def test_reponse_avec_page_et_ouverture(self):
        fichiers._DOC.update(chemin=self.doc, texte=DATASHEET, pages=0, t=time.time(), ocr=None)
        with patch.object(fichiers, "_demander_modele",
                          return_value="La tension maximale est 4,0 V. Ou : page 78, section 5.2") as modele:
            texte = fichiers.question_document("quelle est la tension maximale ?")
        envoye = modele.call_args.args[1]
        self.assertIn("[page 78, section 5.2 Absolute maximum ratings]", envoye)
        self.assertIn("4,0 V", texte)
        self.assertIn("Je t'ouvre la page 78", texte)
        fichiers.ouvrir_a_la_page.assert_called_with(self.doc, 78)

    def test_rien_dans_le_document(self):
        fichiers._DOC.update(chemin=self.doc, texte=DATASHEET, pages=0, t=time.time(), ocr=None)
        with patch.object(fichiers, "_demander_modele") as modele:
            texte = fichiers.question_document("quel est le prix du gateau au chocolat ?")
        self.assertIn("ne le dit pas", texte)
        modele.assert_not_called()

    def test_consulter_trouve_la_datasheet(self):
        fichiers._DOC.update(chemin=None, t=0.0)
        notice = self.d / "tuto stm32 uart.txt"
        notice.write_text("tuto", encoding="utf-8")
        manuel = self.d / "refmanual stm32.txt"
        manuel.write_text(DATASHEET, encoding="utf-8")

        class Trouve:
            def __init__(self, chemin):
                self.chemin, self.dossier, self.score = chemin, False, 2.9
        resultat = type("R", (), {"fichiers": [Trouve(notice), Trouve(manuel), Trouve(self.doc)]})()
        with patch("core.recherche_fichiers.chercher", return_value=resultat), \
                patch.object(fichiers, "_demander_modele", return_value="PA2 et PA3. Ou : page 62"):
            texte = fichiers.consulter_documentation("mon UART du STM32 ne marche pas, quelles broches USART2 ?")
        self.assertIn("D'apres stm32f407vg datasheet.txt", texte)          # datasheet > manuel > tuto
        self.assertIn("PA2 et PA3", texte)

    def test_consulter_rien_sur_le_pc_propose_internet(self):
        fichiers._DOC.update(chemin=None, t=0.0)
        vide = type("R", (), {"fichiers": []})()
        with patch("core.recherche_fichiers.chercher", return_value=vide):
            texte = fichiers.consulter_documentation("quel est le courant max du LM317 ?")
        self.assertIn("Je n'ai pas trouve de documentation pour lm317", texte)
        self.assertIn("Internet", texte)
        self.assertEqual(recherche.router_recherche("oui"), ("chercher_web", {"requete": "lm317 datasheet"}))

    def test_routage(self):
        fichiers._DOC.update(chemin=self.doc, texte=DATASHEET, pages=0, t=time.time(), ocr=None)
        route = fichiers.router_fichiers
        self.assertEqual(route("quelle est la tension maximale ?")[0], "question_document")
        self.assertEqual(route("et sur quelles broches est USART2 TX ?")[0], "question_document")
        self.assertIsNone(route("quelle heure est-il ?"))
        self.assertEqual(route("j'ai un problème avec le LM317, il chauffe")[0], "consulter_documentation")
        self.assertEqual(route("ouvre la datasheet du STM32 et dis-moi la fréquence max")[0],
                         "consulter_documentation")
        fichiers._DOC.update(chemin=None, t=0.0)
        self.assertEqual(route("mon ESP32 ne démarre pas, quelle tension faut-il ?")[0],
                         "consulter_documentation")


class CacheTest(unittest.TestCase):
    def test_document_lu_une_seule_fois(self):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        f = d / "notes.txt"
        f.write_text("Bonjour " * 10, encoding="utf-8")
        with patch.object(fl, "_extraire_texte", wraps=fl._extraire_texte) as lecture, \
                patch.object(fl, "CACHE_DISQUE", d / "cache"):
            fl.extraire_texte(f)
            fl.extraire_texte(f)
        self.assertEqual(lecture.call_count, 1)


if __name__ == "__main__":
    unittest.main()
