"""Garde-fou d'honnetete : aucune action annoncee sans outil reellement execute."""
import unittest
from pathlib import Path

from core import honnetete

ROOT = Path(__file__).resolve().parents[1]


class AffirmationTest(unittest.TestCase):
    def test_affirmations_d_action_detectees(self):
        for texte in ("C'est fait.", "C'est parti, je lance l'opening !", "Je lance la musique.",
                      "J'ai ouvert YouTube pour toi.", "Voilà, c'est lancé.",
                      "J'ai bien ajouté le rendez-vous.",
                      "Le rendez-vous est bien ajouté à votre agenda.",
                      "Le rendez-vous a bien été ajouté à votre agenda.",
                      "La musique est en cours."):
            with self.subTest(texte=texte):
                self.assertTrue(honnetete.affirme_une_action(texte))

    def test_reponses_honnetes_ou_conversation_non_detectees(self):
        for texte in ("Je n'arrive pas à lancer ça : aucun lecteur.", "Il est 14 h 32.",
                      "Je ne peux pas lancer de musique pour l'instant.",
                      "Paris est la capitale de la France.", "Tu veux que je cherche autre chose ?"):
            with self.subTest(texte=texte):
                self.assertFalse(honnetete.affirme_une_action(texte))


class VerifierTest(unittest.TestCase):
    def test_succes_invente_sans_outil_remplace(self):
        self.assertEqual(honnetete.verifier("C'est fait, je lance la musique !", 0),
                         honnetete.AUCUNE_ACTION)
        self.assertEqual(
            honnetete.verifier(
                "Le rendez-vous est bien ajouté à votre agenda.", 0),
            honnetete.AUCUNE_ACTION,
        )

    def test_succes_apres_un_outil_conserve(self):
        self.assertEqual(honnetete.verifier("C'est parti : « Get Lucky ».", 1),
                         "C'est parti : « Get Lucky ».")

    def test_reponse_vide_jamais_c_est_fait(self):
        self.assertEqual(honnetete.verifier("", 0), honnetete.SANS_REPONSE)
        self.assertEqual(honnetete.verifier("   ", 2), honnetete.SANS_REPONSE)

    def test_conversation_sans_outil_inchangee(self):
        self.assertEqual(honnetete.verifier("Il fait beau.", 0), "Il fait beau.")


class BranchementTest(unittest.TestCase):
    def test_plus_aucun_c_est_fait_par_defaut(self):
        jarvis = (ROOT / "jarvis.py").read_text(encoding="utf-8")
        satellite = (ROOT / "core" / "satellite.py").read_text(encoding="utf-8")
        self.assertNotIn('"C\'est fait."', jarvis)
        self.assertNotIn('"C\'est fait."', satellite)
        self.assertIn("honnetete.verifier(texte, appels_outils)", jarvis)
        self.assertIn("honnetete.verifier(", satellite)
        self.assertIn("REGLE ABSOLUE", jarvis)


if __name__ == "__main__":
    unittest.main()
