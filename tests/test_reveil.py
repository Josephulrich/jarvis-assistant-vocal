"""Mot d'activation configurable : modele personnalise, phrase affichee, repli sur Hey Jarvis."""
import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import reveil

ROOT = Path(__file__).resolve().parents[1]


def reglages(**valeurs):
    return lambda cle, defaut=None: valeurs.get(cle, defaut)


class ModeleTest(unittest.TestCase):
    def test_par_defaut_hey_jarvis(self):
        with patch.object(reveil, "reglage", reglages()):
            chemin, perso = reveil.modele_actif()
            self.assertFalse(perso)
            self.assertEqual(chemin.name, "hey_jarvis_v0.1.onnx")
            self.assertEqual(reveil.phrase(), "Hey Jarvis")

    def test_modele_personnalise_et_sa_phrase(self):
        with tempfile.TemporaryDirectory() as d:
            modele = Path(d) / "ok_jarvis.onnx"
            modele.write_bytes(b"onnx")
            with patch.object(reveil, "reglage", reglages(**{
                    "assistant.modele_reveil": str(modele),
                    "assistant.phrase_reveil": "Ok Jarvis"})):
                self.assertEqual(reveil.modele_actif(), (modele, True))
                self.assertEqual(reveil.phrase(), "Ok Jarvis")

    def test_modele_introuvable_repli_sur_hey_jarvis(self):
        # La phrase affichee suit le modele vraiment charge, jamais la config seule.
        with patch.object(reveil, "reglage", reglages(**{
                "assistant.modele_reveil": "modeles_reveil/absent.onnx",
                "assistant.phrase_reveil": "Ok Jarvis"})), \
                self.assertLogs("jarvis.reveil", "WARNING"):
            chemin, perso = reveil.modele_actif()
            self.assertFalse(perso)
            self.assertEqual(chemin.name, "hey_jarvis_v0.1.onnx")
        with patch.object(reveil, "reglage", reglages(**{
                "assistant.modele_reveil": "modeles_reveil/absent.onnx",
                "assistant.phrase_reveil": "Ok Jarvis"})):
            self.assertEqual(reveil.phrase(), "Hey Jarvis")

    def test_chemin_relatif_au_projet(self):
        with patch.object(reveil, "reglage", reglages(**{
                "assistant.modele_reveil": "modeles_reveil/x.onnx"})):
            self.assertEqual(reveil._modele_configure(), ROOT / "modeles_reveil" / "x.onnx")

    def test_modele_par_defaut_charge(self):
        detecteur = reveil.charger()
        self.assertTrue(detecteur.models)


class CalibrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location(
            "calibrer_reveil", ROOT / "scripts" / "calibrer_reveil.py")
        cls.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.module)

    def test_seuil_sous_le_plus_faible_essai(self):
        self.assertEqual(self.module.seuil_conseille([0.42, 0.9, 0.61], 0.5), 0.34)

    def test_seuil_jamais_trop_bas_ni_au_dessus_de_l_actuel(self):
        self.assertEqual(self.module.seuil_conseille([0.16], 0.5), 0.2)
        self.assertEqual(self.module.seuil_conseille([0.95, 0.99], 0.5), 0.5)
        self.assertIsNone(self.module.seuil_conseille([], 0.5))


class BranchementTest(unittest.TestCase):
    def test_jarvis_et_hud_utilisent_la_phrase_configuree(self):
        # jarvis.py est trop lourd a importer (micro, Whisper) : controle statique.
        source = (ROOT / "jarvis.py").read_text(encoding="utf-8")
        self.assertIn("mot_reveil.charger()", source)
        self.assertIn('_hud("reveil", mot_reveil.phrase())', source)
        self.assertNotIn("hey_jarvis_v0.1.onnx", source)
        page = (ROOT / "hud.html").read_text(encoding="utf-8")
        self.assertIn('case "reveil":', page)


if __name__ == "__main__":
    unittest.main()
