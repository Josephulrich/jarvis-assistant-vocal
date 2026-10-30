"""Identite de Jarvis : « qui t'a cree ? » est route sans le LLM vers une reponse fixe
(c'est l'utilisateur qui l'a cree, jamais une entreprise)."""
import unittest
from unittest.mock import patch

from core import registre
from core.routage_intentions import decider_prioritaire
from tools import identite


class RoutageTest(unittest.TestCase):
    def test_questions_d_identite(self):
        for phrase in ("qui t'a créé ?", "Jarvis, qui es-tu ?", "tu as été créé par qui ?",
                       "qui est ton créateur", "c'est qui ton créateur ?", "qui t'a conçu",
                       "es-tu ChatGPT ?", "tu es une IA de Microsoft ?", "présente-toi",
                       "quelle entreprise t'a créé ?", "tu es qui au juste"):
            with self.subTest(phrase=phrase):
                decision = decider_prioritaire(phrase)
                self.assertIsNotNone(decision)
                self.assertEqual(decision.outil, "presenter_jarvis")

    def test_autres_phrases_non_capturees(self):
        for phrase in ("qui a créé Python ?", "crée un fichier", "qui est le président",
                       "qui t'a dit ça", "tu es quoi comme modèle de voiture préféré"):
            with self.subTest(phrase=phrase):
                self.assertFalse(identite.est_question_identite(phrase))


class ReponseTest(unittest.TestCase):
    def test_c_est_l_utilisateur_qui_l_a_cree(self):
        texte = identite.reponse_identite("", "Joseph")
        self.assertIn("C'est toi, Joseph, qui m'as créé", texte)
        self.assertNotIn("créé par Microsoft", texte)

    def test_outil_final_local(self):
        outil = registre.get("presenter_jarvis")
        self.assertTrue(outil.final)
        self.assertFalse(outil.mcp_expose)
        with patch.object(identite.config, "reglage",
                          side_effect=lambda cle, defaut=None: {"assistant.prenom_utilisateur": "Joseph"}.get(cle, defaut)):
            self.assertIn("Joseph", identite.presenter_jarvis())


if __name__ == "__main__":
    unittest.main()
