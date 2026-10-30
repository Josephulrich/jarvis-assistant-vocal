"""Sans cle cloud : Jarvis repond en local, ne propose pas un cloud impossible, et le
bandeau Cloud du HUD a bien une route serveur."""
import unittest
from pathlib import Path
from unittest import mock

import hud
from core import cloud, llm, panneau

ROOT = Path(__file__).resolve().parents[1]


class SansCleCloudTest(unittest.TestCase):
    def tearDown(self):
        llm.reinitialiser()

    def test_mode_qualite_sans_cle_repond_en_local(self):
        llm.reinitialiser()
        with mock.patch("core.routage.mode_actuel", return_value="qualite"), \
                mock.patch.object(cloud, "fournisseur", return_value="openai"), \
                mock.patch.object(llm.OpenAIProvider, "disponible", return_value=False):
            self.assertIsInstance(llm.llm(), llm.OllamaProvider)

    def test_pas_de_demande_cloud_impossible(self):
        with mock.patch.object(cloud, "disponible", return_value=False), \
                mock.patch.object(hud, "confirmation_cloud") as bandeau:
            self.assertFalse(llm.demander_confirmation_cloud("CAO"))
        bandeau.assert_not_called()

    def test_hud_refuse_le_mode_cloud_sans_cle(self):
        with mock.patch.object(cloud, "disponible", return_value=False), \
                mock.patch("core.routage.definir_mode") as definir:
            r = panneau._definir_reglage("mode", "qualite")
        self.assertFalse(r["ok"])
        self.assertIn("local", r["message"])
        definir.assert_not_called()

    def test_bandeau_cloud_a_une_route(self):
        source = (ROOT / "hud.py").read_text(encoding="utf-8")
        self.assertIn('if chemin == "/api/confirmation_cloud":', source)
        self.assertIn("resoudre_confirmation_cloud(reponse == \"oui\")", source)
