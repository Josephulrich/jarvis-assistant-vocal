"""Tests pour le module Vision de JARVIS (capture d'écran, routage, HUD et basculement)."""
import base64
import io
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from PIL import Image

from core import registre
from tools import ecran
from core import llm
from core.routage_intentions import decider_prioritaire, est_demande_vision_ecran


class VisionTests(unittest.TestCase):
    def setUp(self):
        registre.charger_outils()

    def test_outils_vision_sont_n1(self):
        """Vérifie que capture_screen et voir_ecran sont bien des outils de niveau N1."""
        self.assertEqual(registre.niveau("capture_screen"), "N1")
        self.assertEqual(registre.niveau("voir_ecran"), "N1")

    def test_routage_phrase_vocale(self):
        """Vérifie que la phrase demandée par l'utilisateur route directement vers la vision."""
        phrase = "Jarvis, qu'est-ce qu'il y a sur mon écran ?"
        self.assertTrue(est_demande_vision_ecran(phrase))
        decision = decider_prioritaire(phrase)
        self.assertIsNotNone(decision)
        self.assertEqual(decision.type, "vision")
        self.assertEqual(decision.tache, phrase)

    @patch("hud._diffuser")
    @patch("mss.mss")
    def test_capture_screen_sauvegarde_et_diffuse(self, mock_mss, mock_diffuser):
        """Vérifie que capture_screen génère le fichier PNG et diffuse l'événement au HUD."""
        # Créer une fausse image PIL
        fausse_img = Image.new("RGB", (400, 300), color=(10, 20, 30))
        mock_sct_instance = MagicMock()
        mock_sct_instance.monitors = [{"left": 0, "top": 0, "width": 400, "height": 300},
                                      {"left": 0, "top": 0, "width": 400, "height": 300}]
        fausse_capture = MagicMock()
        fausse_capture.size = (400, 300)
        fausse_capture.rgb = fausse_img.tobytes()
        mock_sct_instance.grab.return_value = fausse_capture
        mock_mss.return_value.__enter__.return_value = mock_sct_instance

        res = ecran.capture_screen()
        self.assertIsInstance(res, dict)
        self.assertIn("image", res)
        self.assertEqual(res["image"]["media_type"], "image/jpeg")

        # Vérifie que le fichier temporaire existe
        chemin_temp = ecran.chemin_capture_temp()
        self.assertTrue(chemin_temp.exists())
        self.assertTrue(chemin_temp.name.endswith(".png"))

        # Vérifie la diffusion de l'événement vision au HUD
        mock_diffuser.assert_called()
        appel = mock_diffuser.call_args[0][0]
        self.assertEqual(appel.get("t"), "vision")
        self.assertEqual(appel.get("action"), "capture")
        self.assertIn("/api/vision/capture.png", appel.get("url", ""))

    @patch("core.llm.analyser_vision")
    @patch("tools.ecran.capture_screen")
    def test_voir_ecran_delegue_au_llm(self, mock_capture, mock_analyser):
        """Vérifie que voir_ecran prend la capture et transmet le base64 à analyser_vision."""
        mock_capture.return_value = {
            "image": {"media_type": "image/jpeg", "data": "base64dummydata"},
            "apercu": "Capture test",
        }
        mock_analyser.return_value = "Je vois une fenêtre de terminal ouverte."

        rep = ecran.voir_ecran("Qu'y a-t-il à l'écran ?")
        self.assertEqual(rep, "Je vois une fenêtre de terminal ouverte.")
        mock_analyser.assert_called_once_with(question="Qu'y a-t-il à l'écran ?", image_b64="base64dummydata")

    @patch("core.llm.demander_confirmation_cloud")
    def test_analyser_vision_refus_cloud_reste_local(self, mock_demande):
        """Si le modèle local n'a pas de vision et que l'utilisateur refuse le cloud, JARVIS reste en local."""
        mock_demande.return_value = False
        with patch("core.llm.reglage", side_effect=lambda cle, defaut=None: "" if "modele_vision" in cle else defaut):
            rep = llm.analyser_vision("Que vois-tu ?", "dummy_b64")
            self.assertIn("Je reste en local", rep)
            mock_demande.assert_called_once()

    @patch("core.llm.demander_confirmation_cloud")
    def test_analyser_vision_autorisation_cloud(self, mock_demande):
        """Si l'utilisateur autorise le cloud, analyser_vision bascule vers le provider cloud."""
        mock_demande.return_value = True
        with patch("core.llm.reglage", side_effect=lambda cle, defaut=None: "dummy_cle" if "cle" in cle else defaut):
            with patch("openai.OpenAI") as mock_openai:
                mock_client = MagicMock()
                mock_rep = MagicMock()
                mock_rep.choices = [MagicMock(message=MagicMock(content="Analyse visuelle réussie"))]
                mock_client.chat.completions.create.return_value = mock_rep
                mock_openai.return_value = mock_client

                rep = llm.analyser_vision("Que vois-tu ?", "dummy_b64")
                self.assertEqual(rep, "Analyse visuelle réussie")
                mock_demande.assert_called_once()


if __name__ == "__main__":
    unittest.main()

