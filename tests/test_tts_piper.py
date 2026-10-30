"""Voix Piper multi-locuteurs : choix par nom ou numero (piper.locuteur)."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from core import tts


def reglages(**valeurs):
    return lambda cle, defaut=None: valeurs.get(cle, defaut)


def fournisseur(locuteur, num_speakers=2, carte=None):
    with patch.object(tts, "reglage", reglages(**{"piper.locuteur": locuteur})):
        p = tts.PiperProvider()
    p._voix = SimpleNamespace(config=SimpleNamespace(
        num_speakers=num_speakers,
        speaker_id_map={"jessica": 0, "pierre": 1} if carte is None else carte))
    return p


class LocuteurTest(unittest.TestCase):
    def test_par_nom_sans_tenir_compte_de_la_casse(self):
        self.assertEqual(fournisseur("jessica")._id_locuteur(), 0)
        self.assertEqual(fournisseur("Pierre")._id_locuteur(), 1)

    def test_par_numero(self):
        self.assertEqual(fournisseur("1")._id_locuteur(), 1)
        self.assertEqual(fournisseur(1)._id_locuteur(), 1)

    def test_vide_ou_voix_a_un_seul_locuteur(self):
        self.assertIsNone(fournisseur("")._id_locuteur())
        self.assertIsNone(fournisseur("jessica", num_speakers=1, carte={})._id_locuteur())

    def test_inconnu_ou_hors_limites_retombe_sur_le_defaut(self):
        with self.assertLogs("jarvis", "WARNING"):
            self.assertIsNone(fournisseur("marcel")._id_locuteur())
        with self.assertLogs("jarvis", "WARNING"):
            self.assertIsNone(fournisseur("7")._id_locuteur())

    def test_le_locuteur_est_transmis_a_piper(self):
        p = fournisseur("jessica")
        appels = []

        def synthesize(texte, syn_config=None):
            appels.append(syn_config)
            return [SimpleNamespace(audio_int16_bytes=b"\x00\x00", sample_rate=22050)]

        p._voix.synthesize = synthesize
        with patch.object(p, "_chemin", return_value=SimpleNamespace(exists=lambda: True)):
            audio, freq = p.synthetiser("Bonjour")
        self.assertEqual(appels[0].speaker_id, 0)
        self.assertEqual(freq, 22050)


class PrononciationTest(unittest.TestCase):
    def test_jarvis_se_dit_jarvisse(self):
        with patch.object(tts, "reglage", reglages()):
            self.assertEqual(tts.prononcer("Je suis Jarvis."), "Je suis Jarvisse.")
            self.assertEqual(tts.prononcer("JARVIS, oui."), "Jarvisse, oui.")

    def test_mot_entier_seulement(self):
        with patch.object(tts, "reglage", reglages()):
            self.assertEqual(tts.prononcer("un jarvisien, des jarvises"), "un jarvisien, des jarvises")

    def test_prononciations_configurables(self):
        with patch.object(tts, "reglage", reglages(**{"tts.prononciations": {"Hermes": "Hermèsse"}})):
            self.assertEqual(tts.prononcer("Jarvis et Hermes"), "Jarvis et Hermèsse")

    def test_la_voix_du_pc_et_des_satellites_passe_par_prononcer(self):
        from pathlib import Path
        racine = Path(__file__).resolve().parents[1]
        source = (racine / "jarvis.py").read_text(encoding="utf-8")
        self.assertIn("synthetiser(prononcer(texte))", source)
        self.assertIn("_dire_sapi(prononcer(texte))", source)
        self.assertIn("synthetiser(prononcer(texte))",
                      (racine / "core" / "satellite.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()


class AccentsTest(unittest.TestCase):
    """« ca » est lu « ka » par Piper : les mots sans accent sont corriges avant la voix."""

    def test_mots_restaures_casse_gardee(self):
        from core.tts import restaurer_accents
        self.assertEqual(restaurer_accents("Je cherche ca, deja fait, voila."),
                         "Je cherche ça, déjà fait, voilà.")
        self.assertEqual(restaurer_accents("Ca ressemble a un achat"), "Ça ressemble a un achat")
        self.assertEqual(restaurer_accents("Desole, je n'ai pas reussi"), "Désolé, je n'ai pas réussi")

    def test_rien_d_ambigu_ni_de_sigle(self):
        from core.tts import restaurer_accents
        for texte in ("Le CA de l'entreprise", "Ou est le cas ? La cadre a un cable",
                      "Il a mange la tarte", "Je déjà ça"):
            with self.subTest(texte=texte):
                self.assertEqual(restaurer_accents(texte), texte)
