"""Memoire graphique : Whisper econome et une seule fenetre de contexte pour le modele local.

Sur une carte de 8 Go, Whisper float16 + le modele Ollama debordaient en memoire partagee
(reponses de plusieurs minutes) ; une fenetre de contexte differente forcait un rechargement.
"""
import json
import sys
import unittest
from unittest.mock import MagicMock, patch


class WhisperVramTests(unittest.TestCase):
    def _charger(self, reglages):
        import jarvis
        from core import transcription
        reglage = lambda c, d=None: reglages.get(c, d)  # noqa: E731
        with patch.object(transcription, "moteur", return_value="local"), \
                patch.object(transcription, "whisper_local_disponible", return_value=True), \
                patch.object(jarvis, "_ajouter_dll_nvidia"), \
                patch.object(jarvis.config, "reglage", side_effect=reglage), \
                patch("faster_whisper.WhisperModel", create=True) as whisper:
            jarvis.charger_whisper()
        return whisper

    def test_gpu_en_float16_par_defaut(self):
        whisper = self._charger({})
        self.assertEqual(whisper.call_args.kwargs,
                         {"device": "cuda", "compute_type": "float16"})

    def test_precision_reglable(self):
        whisper = self._charger({"whisper.compute_type": "int8_float16"})
        self.assertEqual(whisper.call_args.kwargs["compute_type"], "int8_float16")


class CouchesGpuTests(unittest.TestCase):
    def test_couches_transmises_seulement_si_reglees(self):
        from core import llm
        for valeur, attendu in ((34, {"num_gpu": 34}), ("34", {"num_gpu": 34}), (0, {"num_gpu": 0}),
                                (None, {}), ("", {})):
            with patch.object(llm, "reglage", lambda c, d=None: valeur):
                self.assertEqual(llm.couches_gpu(), attendu)


class ReflexionTests(unittest.TestCase):
    def test_niveau_de_reflexion_transmis_tel_quel(self):
        from core import llm
        for valeur, attendu in (("low", "low"), (False, False), (True, True), (None, False)):
            with patch.object(llm, "reglage", lambda c, d=None: valeur):
                self.assertEqual(llm.reflexion_ollama(), attendu)


class FenetreContexteTests(unittest.TestCase):
    def test_document_utilise_la_fenetre_de_la_conversation(self):
        from core import llm
        from tools import fichiers
        reponse = MagicMock(status_code=200)
        reponse.json.return_value = {"message": {"content": "Resume."}}
        faux_requests = MagicMock()
        faux_requests.post.return_value = reponse
        with patch("core.routage.mode_actuel", return_value="local"), \
                patch.object(fichiers, "reglage", lambda c, d=None: d), \
                patch.object(llm, "contexte_ollama", return_value=24576), \
                patch.dict(sys.modules, {"requests": faux_requests}):
            fichiers._demander_modele("Systeme.", "Texte.")
        corps = faux_requests.post.call_args.kwargs["json"]
        self.assertEqual(corps["options"]["num_ctx"], 24576)

    def test_etude_sans_reglage_garde_la_fenetre_du_modele_principal(self):
        from tools import etude
        questions = json.dumps({"questions": ["Une ?"]})
        with patch.object(etude, "reglage", lambda c, d=None: d), \
                patch.object(etude, "discuter", return_value=questions) as discuter:
            etude.generer_questions("Les cellules...", "cours.pdf", nombre=1)
        self.assertIsNone(discuter.call_args.kwargs["contexte"])


if __name__ == "__main__":
    unittest.main()
