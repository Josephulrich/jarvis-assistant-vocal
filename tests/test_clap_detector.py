"""Reveil par double clap : detection de niveau sur des signaux synthetiques."""
import unittest
from pathlib import Path

import numpy as np

from core.clap_detector import DetecteurClap

TAUX = 16000
RNG = np.random.default_rng(7)


def silence(secondes, niveau=0.005):
    return (RNG.standard_normal(int(secondes * TAUX)) * niveau).astype(np.float32)


def clap(amplitude=0.8, duree=0.03):
    """Claquement : bruit large bande a attaque instantanee et decroissance rapide."""
    n = int(duree * TAUX)
    enveloppe = np.exp(-np.linspace(0, 6, n))
    return (RNG.standard_normal(n) * amplitude * enveloppe).clip(-1, 1).astype(np.float32)


def voix(secondes=0.6, amplitude=0.5):
    """Son soutenu (voix, musique) : fort, mais bien trop long pour un clap."""
    t = np.arange(int(secondes * TAUX)) / TAUX
    return (amplitude * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


def detecter(signal, **reglages):
    """Envoie le signal par blocs de 80 ms comme jarvis.py ; instants des reveils."""
    d = DetecteurClap(bavard=False, **reglages)
    reveils = []
    for i in range(0, len(signal) - 1280 + 1, 1280):
        if d.analyser(signal[i:i + 1280]):
            reveils.append(round(i / TAUX, 2))
    return reveils


def scene(*morceaux):
    return np.concatenate([silence(1.0)] + list(morceaux) + [silence(1.0)])


class DoubleClapTest(unittest.TestCase):
    def test_double_clap_reveille(self):
        self.assertEqual(len(detecter(scene(clap(), silence(0.3), clap()))), 1)

    def test_clap_seul_ne_reveille_pas(self):
        self.assertEqual(detecter(scene(clap())), [])

    def test_claps_trop_espaces(self):
        self.assertEqual(detecter(scene(clap(), silence(0.9), clap())), [])

    def test_voix_ou_musique_forte_ne_reveille_pas(self):
        self.assertEqual(detecter(scene(voix(), silence(0.3), voix())), [])
        # Une voix entre deux claps annule le premier.
        self.assertEqual(detecter(scene(clap(), voix(0.4), clap())), [])

    def test_claps_trop_faibles_sous_le_seuil(self):
        faible = scene(clap(0.15), silence(0.3), clap(0.15))
        self.assertEqual(detecter(faible), [])
        self.assertEqual(len(detecter(faible, seuil=0.10)), 1)   # seuil baisse -> detecte

    def test_piece_bruyante_exige_un_clap_net(self):
        global RNG

        def piece_bruyante(amplitude):
            global RNG
            RNG = np.random.default_rng(42)      # tirage fixe : test reproductible
            return np.concatenate([silence(1.5, niveau=0.05), clap(amplitude), silence(0.3, 0.05),
                                   clap(amplitude), silence(1.0, 0.05)])

        # Un clap net ressort du bruit de fond : reveil avec les reglages par defaut.
        self.assertEqual(len(detecter(piece_bruyante(0.5))), 1)
        # Un clap faible noye dans le bruit : ignore, sauf en assouplissant fond et attaque.
        self.assertEqual(detecter(piece_bruyante(0.2)), [])
        self.assertEqual(len(detecter(piece_bruyante(0.2), facteur_fond=2.0, attaque_min=2.0)), 1)

    def test_rire_ha_ha_grave_ne_reveille_pas(self):
        """Deux eclats brefs et forts mais graves (voix) : ressemblent a clap-clap."""
        def eclat_voix():
            t = np.arange(int(0.06 * TAUX)) / TAUX
            son = sum(np.sin(2 * np.pi * 180 * k * t) / k for k in range(1, 8))
            return (0.5 * son / np.max(np.abs(son))).astype(np.float32)
        self.assertEqual(detecter(scene(eclat_voix(), silence(0.12), eclat_voix())), [])

    def test_attaque_progressive_ne_reveille_pas(self):
        """Son bref et aigu mais qui monte en 40 ms (toux, souffle) : pas un clap."""
        def montee():
            n = int(0.06 * TAUX)
            enveloppe = np.minimum(np.linspace(0, 1.5, n), 1.0) * np.exp(-np.linspace(0, 2, n))
            return (RNG.standard_normal(n) * 0.5 * enveloppe).clip(-1, 1).astype(np.float32)
        self.assertEqual(detecter(scene(montee(), silence(0.2), montee())), [])

    def test_calibration_explique_les_rejets(self):
        from unittest.mock import patch
        t = np.arange(int(0.06 * TAUX)) / TAUX
        grave = (0.6 * np.sin(2 * np.pi * 200 * t)).astype(np.float32)
        with patch("core.clap_detector._console") as console:
            d = DetecteurClap(detail=True)
            signal = scene(grave)
            for i in range(0, len(signal) - 1280 + 1, 1280):
                d.analyser(signal[i:i + 1280])
        messages = " ".join(c.args[0] for c in console.call_args_list)
        self.assertIn("son ignore", messages)
        self.assertIn("brillance", messages)

    def test_pas_de_double_reveil_juste_apres(self):
        rafale = scene(clap(), silence(0.3), clap(), silence(0.3), clap(), silence(0.3), clap())
        self.assertEqual(len(detecter(rafale)), 1)               # pause apres reveil

    def test_reinitialiser_oublie_le_premier_clap(self):
        d = DetecteurClap(bavard=False)
        signal = np.concatenate([silence(1.0), clap(), silence(0.2)])   # 2e clap encore attendu
        for i in range(0, len(signal) - 1280 + 1, 1280):
            d.analyser(signal[i:i + 1280])
        self.assertIsNotNone(d.premier_clap)
        d.reinitialiser()
        self.assertIsNone(d.premier_clap)

    def test_messages_console_pour_calibrer(self):
        from unittest.mock import patch
        with patch("core.clap_detector._console") as console:
            d = DetecteurClap()
            signal = scene(clap(), silence(0.3), clap())
            for i in range(0, len(signal) - 1280 + 1, 1280):
                d.analyser(signal[i:i + 1280])
        messages = [c.args[0] for c in console.call_args_list]
        self.assertTrue(messages[0].startswith("Clap 1 detecte"))
        self.assertIn("Clap 2 detecte", messages[1])
        self.assertIn("reveil JARVIS", messages[1])


class BranchementTest(unittest.TestCase):
    def test_jarvis_ecoute_les_claps_en_parallele_du_mot_de_reveil(self):
        source = (Path(__file__).resolve().parents[1] / "jarvis.py").read_text(encoding="utf-8")
        self.assertIn("detecteur_clap.analyser(bloc)", source)
        self.assertIn("if score_reveil < SEUIL_REVEIL and not clap:", source)
        self.assertIn("tampon.clear()", source)


if __name__ == "__main__":
    unittest.main()
