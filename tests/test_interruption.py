"""Interruption vocale (« stop », « attends », « tais-toi ») pendant que Jarvis parle :
annuleur d'echo sur signaux synthetiques (sans micro ni Whisper), lecture stricte des
mots d'arret, decision Whisper (modele simule) et branchement dans jarvis.py."""
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from core import interruption as I

ROOT = Path(__file__).resolve().parents[1]
TAUX = I.TAUX


def voix_synthetique(secondes, graine, f0=140.0):
    """Signal « parole » : harmoniques a hauteur variable, syllabes (~4 Hz) et souffle."""
    rng = np.random.default_rng(graine)
    n = int(secondes * TAUX)
    t = np.arange(n) / TAUX
    hauteur = f0 * (1 + 0.15 * np.sin(2 * np.pi * 0.7 * t + rng.uniform(0, 6)))
    phase = 2 * np.pi * np.cumsum(hauteur) / TAUX
    son = sum(np.sin(k * phase) / k for k in range(1, 12))
    syllabes = np.clip(np.sin(2 * np.pi * 4.0 * t + rng.uniform(0, 6)), 0, None) ** 2
    pauses = np.repeat(rng.random(int(secondes * 3) + 1) > 0.2, TAUX // 3 + 1)[:n]
    return (0.15 * son * syllabes * pauses + 0.003 * rng.normal(size=n)).astype(np.float32)


def piece(retard=0.18, graine=0):
    """Reponse de la piece : son direct + reverberation (energie egale au direct)."""
    rng = np.random.default_rng(graine)
    queue = rng.normal(size=int(0.25 * TAUX)) * np.exp(-np.arange(int(0.25 * TAUX)) / (0.05 * TAUX))
    queue *= np.sqrt(1.0 / np.sum(queue ** 2))
    ri = np.zeros(int(retard * TAUX) + len(queue))
    ri[int(retard * TAUX)] = 1.0
    ri[int(retard * TAUX):] += queue
    return ri


def micro(jarvis, gain_echo=0.6, voix=None, instant=0.0, graine=1):
    echo = np.convolve(jarvis, piece())[:len(jarvis) + 8000] * gain_echo
    signal = echo + np.random.default_rng(graine).normal(0, 0.003, len(echo))
    if voix is not None:
        i = int(instant * TAUX)
        signal[i:i + len(voix)] += voix[:len(signal) - i]
    return signal.astype(np.float32)


def jouer(detecteur, jarvis, signal):
    """Rejoue le micro bloc par bloc ; renvoie [(instant de fin, extrait)]."""
    detecteur.debut(jarvis, TAUX, 0.0)
    captures = []
    for k in range(len(signal) // I.BLOC):
        t = (k + 1) * I.BLOC / TAUX
        extrait = detecteur.bloc(signal[k * I.BLOC:(k + 1) * I.BLOC], t)
        if extrait is not None:
            captures.append((t, extrait))
    return captures


class AnnuleurEchoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.jarvis = voix_synthetique(8.0, graine=10)
        cls.det = I.Detecteur()
        cls.premiere = jouer(cls.det, cls.jarvis, micro(cls.jarvis))     # calibrage de session

    def test_retard_enceinte_micro_estime(self):
        self.assertAlmostEqual(self.det.retard, 0.18, delta=0.015)

    def test_jarvis_seul_ne_declenche_rien(self):
        for gain in (0.4, 0.8):
            with self.subTest(gain=gain):
                autre = voix_synthetique(8.0, graine=11)
                self.assertEqual(jouer(self.det, autre, micro(autre, gain_echo=gain, graine=5)), [])

    def test_ta_voix_par_dessus_est_capturee_sans_celle_de_jarvis(self):
        jarvis = voix_synthetique(8.0, graine=12)
        toi = voix_synthetique(0.5, graine=99, f0=210.0) * 3
        captures = jouer(self.det, jarvis, micro(jarvis, gain_echo=0.8, voix=toi, instant=4.0))
        self.assertTrue(captures, "la voix par-dessus n'a pas ete capturee")
        t, extrait = captures[0]
        self.assertGreaterEqual(t, 4.0)
        self.assertLess(t, 5.4)                      # capture rendue moins de 1,4 s apres le debut du mot
        self.assertGreater(self.det.pic, I.Detecteur().seuil)

    def test_changement_de_volume_ne_fait_pas_parler_jarvis(self):
        jarvis = voix_synthetique(8.0, graine=13)
        self.assertEqual(jouer(self.det, jarvis, micro(jarvis, gain_echo=1.2, graine=7)), [])

    def test_reechantillonnage_vers_16k(self):
        audio = (np.sin(np.arange(22050) / 10) * 1000).astype(np.int16)
        self.assertEqual(len(I.reechantillonner(audio, 22050)), 16000)
        self.assertLessEqual(float(np.abs(I.reechantillonner(audio, 22050)).max()), 1.0)


class OrdreArretTest(unittest.TestCase):
    def test_ordres_reconnus(self):
        cas = {"Stop.": "relance", "Attends !": "relance", "Tais-toi.": "relance",
               "tais toi": "relance", "Jarvis, stop.": "relance", "Non, attends.": "relance",
               "Chut !": "relance", "Arrête-toi.": "relance", "Stop, s'il te plaît.": "relance",
               "Laisse tomber.": "fin", "C'est bon, merci.": "fin", "Ok merci": "fin"}
        for texte, attendu in cas.items():
            with self.subTest(texte=texte):
                self.assertEqual(I.ordre_arret(texte), attendu)

    def test_reste_de_la_voix_de_jarvis_ou_phrase_normale_ignores(self):
        for texte in ("Il y a un panneau stop.", "Attendez que la voie soit libre.",
                      "Il y a une minute", "Pardon", "C'est tout.", "Et toi ?", "",
                      "Sous-titres réalisés par la communauté d'Amara.org",
                      "stop stop stop stop stop stop stop"):
            with self.subTest(texte=texte):
                self.assertIsNone(I.ordre_arret(texte))


class TranscrireArretTest(unittest.TestCase):
    def whisper(self, reponses):
        appels = []

        def transcribe(audio, **options):
            appels.append(options.get("initial_prompt"))
            texte, silence = reponses[len(appels) - 1]
            return [SimpleNamespace(text=texte, no_speech_prob=silence)], None
        return SimpleNamespace(transcribe=transcribe), appels

    def test_sans_indice_d_abord(self):
        w, appels = self.whisper([("Stop.", 0.05)])
        self.assertEqual(I.transcrire_arret(w, np.zeros(8000, np.float32), pic=100), ("relance", "Stop."))
        self.assertEqual(appels, [None])

    def test_indice_seulement_si_preuve_acoustique_forte(self):
        w, appels = self.whisper([("C'est tout.", 0.1), ("Stop.", 0.05)])
        self.assertEqual(I.transcrire_arret(w, np.zeros(8000, np.float32), pic=80)[0], "relance")
        self.assertEqual(appels, [None, I.INVITE])
        w, appels = self.whisper([("C'est tout.", 0.1), ("Stop.", 0.05)])
        self.assertIsNone(I.transcrire_arret(w, np.zeros(8000, np.float32), pic=10)[0])
        self.assertEqual(appels, [None])

    def test_silence_probable_ne_coupe_pas(self):
        w, _ = self.whisper([("Silence.", 0.8), ("Silence.", 0.7)])
        self.assertIsNone(I.transcrire_arret(w, np.zeros(8000, np.float32), pic=100)[0])


class PriseDeParoleTest(unittest.TestCase):
    """Couper Jarvis par une vraie question, jamais par un reste de sa propre voix."""

    extrait = np.zeros(8000, np.float32)

    def whisper(self, reponses):
        # Preuve forte : un second essai avec l'indice « Stop » suit ; meme texte entendu.
        return TranscrireArretTest.whisper(self, reponses + reponses[-1:])

    def test_vraie_question_coupe_et_ecoute(self):
        w, _ = self.whisper([("Attends, et pour les volcans ?", 0.05)])
        self.assertEqual(
            I.transcrire_interruption(w, self.extrait, pic=40,
                                      dit_par_jarvis="Les plaques glissent les unes sur les autres."),
            ("question", "Attends, et pour les volcans ?"))

    def test_reste_de_la_voix_de_jarvis_ne_coupe_pas(self):
        w, _ = self.whisper([("les plaques glissent sur les autres", 0.05)])
        decision, _ = I.transcrire_interruption(
            w, self.extrait, pic=40,
            dit_par_jarvis="Les plaques glissent les unes sur les autres.")
        self.assertIsNone(decision)

    def test_preuve_acoustique_faible_ne_coupe_pas(self):
        w, _ = self.whisper([("Et pour les volcans ?", 0.05)])
        self.assertIsNone(I.transcrire_interruption(w, self.extrait, pic=8)[0])

    def test_un_seul_mot_ne_suffit_pas(self):
        w, _ = self.whisper([("Volcans.", 0.05)])
        self.assertIsNone(I.transcrire_interruption(w, self.extrait, pic=40)[0])

    def test_silence_probable_ne_coupe_pas(self):
        w, _ = self.whisper([("Et pour les volcans ?", 0.8)])
        self.assertIsNone(I.transcrire_interruption(w, self.extrait, pic=40)[0])

    def test_mot_d_arret_reste_prioritaire(self):
        w, _ = self.whisper([("Stop.", 0.05)])
        self.assertEqual(I.transcrire_interruption(w, self.extrait, pic=40)[0], "relance")

    def test_est_prise_de_parole(self):
        self.assertTrue(I.est_prise_de_parole("Et la Lune, elle bouge ?"))
        self.assertFalse(I.est_prise_de_parole("euh ok merci"))
        self.assertFalse(I.est_prise_de_parole("montagnes volcans", "Des montagnes et des volcans."))


class BrancheDansJarvisTest(unittest.TestCase):
    def test_jarvis_utilise_l_annuleur_et_la_reference_jouee(self):
        # jarvis.py est trop lourd a importer (micro, Whisper) : controle statique.
        source = (ROOT / "jarvis.py").read_text(encoding="utf-8")
        self.assertIn("_LECTURE.update(audio=audio, taux=frequence, t0=time.monotonic()", source)
        self.assertIn("detecteur.bloc(bloc, fin_bloc)", source)
        self.assertIn("transcrire_interruption(", source)
        self.assertIn('" ".join(_LECTURE["textes"])', source)   # anti-echo : ce que Jarvis dit
        self.assertIn("tampon.append(_DEBUT_QUESTION[0])", source)
        self.assertNotIn('"minute"', source)       # « il y a une minute » coupait Jarvis


if __name__ == "__main__":
    unittest.main()
