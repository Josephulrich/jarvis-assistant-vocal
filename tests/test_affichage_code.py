"""Un bloc de code s'affiche et ne se lit pas, meme arrive par morceaux pendant la parole."""
import unittest

from core.parole_flux import DecoupeurPhrases, FiltreCode
from core.util import ANNONCE_CODE, parole_sans_code


class ParoleSansCodeTests(unittest.TestCase):
    def test_bloc_retire_et_annonce(self):
        texte = "Voici le programme.\n```python\nprint('bonjour')\n```\nDis-moi si ca te va."
        self.assertEqual(parole_sans_code(texte), f"Voici le programme. Dis-moi si ca te va. {ANNONCE_CODE}")

    def test_bloc_seul(self):
        self.assertEqual(parole_sans_code("```c\nint a;\n```"), ANNONCE_CODE)

    def test_bloc_non_ferme(self):
        self.assertEqual(parole_sans_code("Voici.\n```python\nprint(1)"), f"Voici. {ANNONCE_CODE}")

    def test_texte_normal_intact(self):
        self.assertEqual(parole_sans_code("Bonjour Joseph."), "Bonjour Joseph.")

    def test_code_en_ligne_sans_accents_graves(self):
        self.assertEqual(parole_sans_code("Utilise `print`."), "Utilise print.")


class FiltreCodeTests(unittest.TestCase):
    def _flux(self, *fragments):
        filtre = FiltreCode()
        return "".join(filtre.filtrer(f) for f in fragments), filtre.vu

    def test_sans_code(self):
        self.assertEqual(self._flux("Bonjour ", "Joseph."), ("Bonjour Joseph.", False))

    def test_bloc_en_un_fragment(self):
        self.assertEqual(self._flux("Avant ```py\nx = 1\n``` apres"), ("Avant  apres", True))

    def test_marque_coupee_entre_deux_fragments(self):
        self.assertEqual(self._flux("Avant `", "``py\nsecret()\n`", "`` apres"), ("Avant  apres", True))

    def test_code_jamais_laisse_passer_meme_par_petits_morceaux(self):
        texte = "Voici.\n```python\nimport os\nprint('fin')\n```\nVoila."
        sortie, vu = self._flux(*texte)
        self.assertNotIn("import", sortie)
        self.assertNotIn("print", sortie)
        self.assertIn("Voila.", sortie)
        self.assertTrue(vu)

    def test_accent_grave_isole_conserve(self):
        filtre = FiltreCode()
        self.assertEqual(filtre.filtrer("a`b ") + filtre.filtrer("c"), "a`b c")


class DecoupeurTests(unittest.TestCase):
    def test_phrases_et_annonce_unique(self):
        d = DecoupeurPhrases()
        phrases = d.ajouter("Voici le code. ```python\nprint(1)\n``` ")
        phrases += d.ajouter("```js\nf()\n``` Termine. ")
        self.assertEqual(phrases.count(ANNONCE_CODE), 1)
        self.assertIn("Voici le code.", phrases)
        self.assertNotIn("print", " ".join(phrases))
        self.assertNotIn("f()", " ".join(phrases))


if __name__ == "__main__":
    unittest.main()
