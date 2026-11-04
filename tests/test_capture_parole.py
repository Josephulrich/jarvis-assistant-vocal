"""Apres le mot d'activation, Jarvis attend que l'on parle : le bip n'est pas une phrase."""
import unittest
from unittest.mock import patch

import numpy as np

import jarvis

BLOC = 0.08
SON = np.full(jarvis.BLOC, 0.05, dtype=np.float32)
SILENCE = np.zeros(jarvis.BLOC, dtype=np.float32)
MOT_ACTIVATION = np.full(jarvis.TAUX, 0.05, dtype=np.float32)


class Micro:
    """Rejoue des blocs ; chaque lecture fait avancer l'horloge de 80 ms."""

    def __init__(self, sequence):
        self.sequence = iter(sequence)
        self.instant = 0.0

    def lire(self, _flux):
        self.instant += BLOC
        return next(self.sequence, SILENCE)


def secondes(duree):
    return round(duree / BLOC)


class CaptureTests(unittest.TestCase):
    def capturer(self, sequence, tampon=(), **options):
        micro = Micro(sequence)
        tampon = list(tampon)
        with patch.object(jarvis, "lire_bloc", micro.lire), \
                patch.object(jarvis, "_hud"), \
                patch.object(jarvis.time, "time", lambda: micro.instant), \
                patch.object(jarvis, "SEUIL_SILENCE", 0.01), \
                patch.object(jarvis, "SILENCE_FIN", 1.2):
            return jarvis.capturer(None, tampon, **options), tampon

    def test_on_attend_celui_qui_prend_trois_secondes_pour_parler(self):
        phrase = [SILENCE] * secondes(3) + [SON] * secondes(2)
        audio, _ = self.capturer(phrase, [MOT_ACTIVATION], attente_debut=6)
        self.assertGreaterEqual(len(audio), jarvis.TAUX * 5)

    def test_le_bip_seul_n_est_pas_une_phrase(self):
        audio, tampon = self.capturer([SON, SILENCE], [MOT_ACTIVATION], attente_debut=6)
        self.assertIsNone(audio)
        self.assertEqual(tampon, [])

    def test_le_bip_ne_raccourcit_pas_l_attente(self):
        phrase = [SON] + [SILENCE] * secondes(3) + [SON] * secondes(1)
        audio, _ = self.capturer(phrase, [MOT_ACTIVATION], attente_debut=6)
        self.assertIsNotNone(audio)

    def test_silence_rien_n_est_envoye_a_whisper(self):
        audio, _ = self.capturer([], [MOT_ACTIVATION], attente_debut=6)
        self.assertIsNone(audio)

    def test_la_phrase_s_arrete_au_silence(self):
        phrase = [SON] * secondes(1)
        audio, _ = self.capturer(phrase, attente_debut=6)
        self.assertLess(len(audio) / jarvis.TAUX, 2.5)

    def test_phrase_deja_commencee_garde_un_oui_bref(self):
        tampon = [SON] * 4
        audio, _ = self.capturer([SILENCE] * secondes(2), tampon, parole_commencee=True)
        self.assertIsNotNone(audio)


class TranscriptionVideTests(unittest.TestCase):
    def test_jarvis_dit_qu_il_n_a_pas_compris(self):
        class Muet:
            def transcribe(self, *_a, **_k):
                return [], None

        with patch.object(jarvis, "dire") as dire, patch.object(jarvis, "_hud"):
            self.assertFalse(jarvis.traiter(SON, Muet(), [], None, None))
        dire.assert_called_once_with("Je n'ai pas compris.")


if __name__ == "__main__":
    unittest.main()
