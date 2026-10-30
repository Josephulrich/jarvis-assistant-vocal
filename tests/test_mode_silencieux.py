"""Mode silencieux visuel : jamais memorise par accident, toujours signale."""
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from tools import reponses

ROOT = Path(__file__).resolve().parents[1]


class ModeSilencieuxTest(unittest.TestCase):
    def test_active_a_la_voix_il_ne_survit_pas_au_redemarrage(self):
        overlay = MagicMock()
        with patch.object(reponses, "_overlay", overlay), \
                patch.object(reponses, "definir") as definir, patch("builtins.print"):
            reponse = reponses.mode_silencieux_visuel(True)
        overlay.set_muet.assert_called_once_with(True)
        self.assertNotIn(("overlay.muet_visuel", True), [c.args for c in definir.call_args_list])
        self.assertIn("remets la voix", reponse)

    def test_desactive_efface_aussi_le_reglage_permanent(self):
        overlay = MagicMock()
        with patch.object(reponses, "_overlay", overlay), \
                patch.object(reponses, "definir") as definir, patch("builtins.print"):
            self.assertEqual(reponses.mode_silencieux_visuel(False), "Je reparle normalement.")
        overlay.set_muet.assert_called_once_with(False)
        definir.assert_any_call("overlay.muet_visuel", False)

    def test_description_exclut_couper_le_son(self):
        from core import registre
        description = registre.get("mode_silencieux_visuel").description
        self.assertIn("JAMAIS pour « coupe le son »", description)

    def test_avertissement_au_demarrage(self):
        source = (ROOT / "jarvis.py").read_text(encoding="utf-8")
        self.assertIn("mode silencieux visuel ACTIF", source)


if __name__ == "__main__":
    unittest.main()
