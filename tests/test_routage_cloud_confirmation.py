"""Tests unitaires pour la confirmation de basculement cloud (confidentialité)."""
import unittest
from unittest.mock import MagicMock, patch
from core import llm
from core.confirmation_vocale import OUI, NON, TOUJOURS, interpreter_confirmation


class TestConfirmationCloud(unittest.TestCase):
    def setUp(self):
        llm.reinitialiser_session_cloud()
        # une cle cloud est supposee presente : sans cle, aucune demande n'est faite
        self._cloud = patch("core.cloud.disponible", return_value=True)
        self._cloud.start()

    def tearDown(self):
        self._cloud.stop()
        llm.reinitialiser_session_cloud()

    def test_interpretation_vocale_specifique(self):
        self.assertEqual(interpreter_confirmation("accepte"), OUI)
        self.assertEqual(interpreter_confirmation("accepter"), OUI)
        self.assertEqual(interpreter_confirmation("reste en local"), NON)
        self.assertEqual(interpreter_confirmation("rester en local"), NON)
        self.assertEqual(interpreter_confirmation("oui, toujours"), TOUJOURS)
        self.assertEqual(interpreter_confirmation("non"), NON)

    @patch("core.voix.parler")
    @patch("hud.confirmation_cloud")
    def test_confirmation_acceptee(self, mock_hud, mock_voix):
        import threading
        # Simule une réponse utilisateur "oui" après 0.05 seconde
        def repondre_oui():
            import time
            time.sleep(0.05)
            self.assertTrue(llm.attente_confirmation_cloud())
            llm.resoudre_confirmation_cloud("oui")

        threading.Thread(target=repondre_oui, daemon=True).start()
        accord = llm.demander_confirmation_cloud("contexte lourd")
        self.assertTrue(accord)
        self.assertFalse(llm.attente_confirmation_cloud())
        mock_voix.assert_called_once()
        mock_hud.assert_any_call(True, raison="contexte lourd")
        mock_hud.assert_any_call(False)

    @patch("core.voix.parler")
    @patch("hud.confirmation_cloud")
    def test_confirmation_refusee(self, mock_hud, mock_voix):
        import threading
        def repondre_non():
            import time
            time.sleep(0.05)
            llm.resoudre_confirmation_cloud("reste en local")

        threading.Thread(target=repondre_non, daemon=True).start()
        accord = llm.demander_confirmation_cloud("échec local")
        self.assertFalse(accord)
        self.assertFalse(llm.attente_confirmation_cloud())

    @patch("core.voix.parler")
    @patch("hud.confirmation_cloud")
    def test_memoire_session(self, mock_hud, mock_voix):
        import threading
        def repondre_toujours():
            import time
            time.sleep(0.05)
            llm.resoudre_confirmation_cloud("oui, toujours")

        threading.Thread(target=repondre_toujours, daemon=True).start()
        premier_accord = llm.demander_confirmation_cloud("contexte lourd")
        self.assertTrue(premier_accord)

        # Deuxième appel : la session s'en souvient sans redemander
        mock_voix.reset_mock()
        deuxieme_accord = llm.demander_confirmation_cloud("contexte lourd 2")
        self.assertTrue(deuxieme_accord)
        mock_voix.assert_not_called()

    @patch("core.llm._EVENT_CONFIRMATION_CLOUD.wait", return_value=False)
    @patch("core.voix.parler")
    @patch("hud.confirmation_cloud")
    def test_expiration_delai_30s_maintient_local(self, mock_hud, mock_voix, mock_wait):
        accord = llm.demander_confirmation_cloud("délai dépassé")
        self.assertFalse(accord)

    @patch("core.llm.demander_confirmation_cloud", return_value=False)
    def test_ollama_contexte_lourd_refus_retourne_erreur_claire(self, mock_demande):
        provider = llm.OllamaProvider()
        # Contexte lourd > 12000 caractères
        gros_texte = "A" * 15000
        historique = [{"role": "user", "content": gros_texte}]

        with patch.object(provider, "_chat", side_effect=Exception("Context window exceeded")):
            rep = provider.repondre("systeme", historique, [])

        mock_demande.assert_called_once_with("contexte lourd")
        self.assertEqual(rep.stop_reason, "end")
        self.assertIn("Je reste en local, mais je ne peux pas traiter cette demande car elle est trop lourde.", rep.content[0].text)

    @patch("core.llm.demander_confirmation_cloud", return_value=True)
    def test_ollama_contexte_lourd_accepte_bascule_cloud(self, mock_demande):
        provider = llm.OllamaProvider()
        gros_texte = "A" * 15000
        historique = [{"role": "user", "content": gros_texte}]

        mock_cloud = MagicMock()
        mock_cloud.repondre.return_value = llm.Reponse("end", [llm.Bloc("text", text="Réponse cloud")])

        with patch("core.llm.fournisseur_cloud", return_value=mock_cloud):
            rep = provider.repondre("systeme", historique, [])

        mock_demande.assert_called_once_with("contexte lourd")
        mock_cloud.repondre.assert_called_once()
        self.assertEqual(rep.content[0].text, "Réponse cloud")


if __name__ == "__main__":
    unittest.main()

