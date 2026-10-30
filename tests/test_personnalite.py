"""Personnalite de Jarvis : nom de l'assistant, prenom de l'utilisateur, presets."""
from __future__ import annotations

import unittest
from pathlib import Path

from core import personnalite

ROOT = Path(__file__).resolve().parents[1]


class PersonaTest(unittest.TestCase):
    def test_chaque_preset_se_presente_comme_jarvis(self):
        for nom in personnalite.PRESETS:
            self.assertIn("Jarvis", personnalite.persona(nom), nom)

    def test_aucune_reference_a_stark(self):
        for nom in personnalite.PRESETS:
            texte = personnalite.persona(nom, "Joseph").lower()
            for interdit in ("stark", "tony", "monsieur"):
                self.assertNotIn(interdit, texte, nom)

    def test_prenom_ajoute_a_la_consigne(self):
        texte = personnalite.persona("jarvis_sarcastique", "Joseph")
        self.assertIn("appelle-le Joseph", texte)

    def test_sans_prenom_aucune_consigne_de_nom(self):
        for prenom in ("", "   ", None):
            texte = personnalite.persona("neutre", prenom)
            self.assertTrue(texte.startswith(personnalite.PRESETS["neutre"]))
            self.assertNotIn("appelle-le", texte)

    def test_preset_inconnu_retombe_sur_le_defaut(self):
        self.assertTrue(personnalite.persona("inexistant").startswith(
            personnalite.PRESETS[personnalite.DEFAUT]))


class IdentiteTest(unittest.TestCase):
    def test_createur_est_l_utilisateur_jamais_une_entreprise(self):
        for nom in personnalite.PRESETS:
            texte = personnalite.persona(nom, "Joseph")
            self.assertIn("C'est Joseph qui t'a cree et assemble", texte)
            self.assertIn("c'est Joseph qui m'a cree", texte)
            for entreprise in ("Microsoft", "OpenAI", "Alibaba"):
                self.assertIn(f"ni {entreprise}", texte)

    def test_createur_configure_prioritaire(self):
        self.assertIn("C'est Marie qui t'a cree", personnalite.persona("neutre", "Joseph", "Marie"))

    def test_sans_nom_le_createur_reste_l_utilisateur(self):
        texte = personnalite.persona("concis")
        self.assertIn("cree et assemble par ton utilisateur", texte)
        self.assertIn("Microsoft", texte)


class NormaliserTest(unittest.TestCase):
    def test_formulations_vocales(self):
        self.assertEqual(personnalite.normaliser("mode Jarvis"), "jarvis_sarcastique")
        self.assertEqual(personnalite.normaliser("sois plus sarcastique"),
                         "jarvis_sarcastique")
        self.assertEqual(personnalite.normaliser("mode concis"), "concis")
        self.assertEqual(personnalite.normaliser("redeviens normal"), "neutre")


class BrancheDansJarvisTest(unittest.TestCase):
    def test_jarvis_transmet_le_prenom_configure(self):
        # jarvis.py est trop lourd a importer (micro, Whisper) : controle statique.
        source = (ROOT / "jarvis.py").read_text(encoding="utf-8")
        self.assertIn('config.reglage("assistant.prenom_utilisateur", "")', source)
        self.assertIn('config.reglage("assistant.createur", "")', source)

    def test_regles_de_base_refusent_une_entreprise_createur(self):
        source = (ROOT / "jarvis.py").read_text(encoding="utf-8")
        debut = source.index("SYSTEME_BASE = (")
        regles = source[debut:source.index("\n)\n", debut)]
        for entreprise in ("Microsoft", "OpenAI", "Alibaba"):
            self.assertIn(entreprise, regles)


if __name__ == "__main__":
    unittest.main()
