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


class CaractereTest(unittest.TestCase):
    def test_jarvis_est_la_personnalite_par_defaut(self):
        self.assertEqual(personnalite.DEFAUT, "jarvis_sarcastique")

    def test_le_caractere_bannit_les_tournures_robotiques(self):
        texte = personnalite.PRESETS["jarvis_sarcastique"]
        for tournure in ("en tant qu'IA", "n'hesitez pas"):
            self.assertIn(tournure, texte)
        self.assertIn("INTERDIT", texte)


class ContexteDuMomentTest(unittest.TestCase):
    def test_session_et_retour_apres_une_pause(self):
        s = personnalite.Session(pause=20 * 60)
        self.assertEqual(s.tour(1000.0), (0.0, None))
        self.assertEqual(s.tour(1600.0), (600.0, None))          # on se parlait deja
        duree, absence = s.tour(1600.0 + 3 * 3600)                # retour 3 h plus tard
        self.assertEqual((duree, absence), (0.0, 3 * 3600))

    def test_contexte_humain_sans_reciter(self):
        import datetime as dt
        nuit = personnalite.contexte_du_moment(dt.datetime(2026, 10, 30, 4, 15))
        self.assertIn("vendredi 30 octobre, 4 h 15 (nuit)", nuit)
        self.assertIn("Il est tard", nuit)
        self.assertIn("ne les recite jamais", nuit)
        jour = personnalite.contexte_du_moment(dt.datetime(2026, 10, 30, 10, 0), 45 * 60)
        self.assertNotIn("Il est tard", jour)
        self.assertIn("depuis 45 min", jour)
        retour = personnalite.contexte_du_moment(dt.datetime(2026, 10, 30, 10, 0), 0, 2 * 3600 + 300)
        self.assertIn("revient apres 2 h 05", retour)

    def test_moments(self):
        attendus = {7: "matin", 13: "midi", 15: "apres-midi", 20: "soir", 23: "nuit", 2: "nuit"}
        for heure, moment in attendus.items():
            self.assertEqual(personnalite.moment_de_la_journee(heure), moment)


class BrancheDansJarvisTest(unittest.TestCase):
    def test_contexte_ajoute_en_fin_de_consigne(self):
        source = (ROOT / "jarvis.py").read_text(encoding="utf-8")
        self.assertIn("personnalite.contexte_du_moment(", source)
        self.assertLess(source.index("systeme = _systeme_du_jour()"),
                        source.index("personnalite.contexte_du_moment("))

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
