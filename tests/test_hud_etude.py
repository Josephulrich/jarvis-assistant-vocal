import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import hud


class HudEtudeTest(unittest.TestCase):
    def test_accepte_un_pdf_sous_nom_assaini_et_genere_les_questions(self):
        with tempfile.TemporaryDirectory() as temporaire:
            dossier = Path(temporaire) / "cours"
            with patch.object(hud, "_DOSSIER_COURS", dossier), \
                    patch("tools.etude._charger", side_effect=lambda nom: (
                        "Contenu du cours", Path(nom), "")) as charger, \
                    patch("tools.etude.generer_questions",
                          return_value="Voici 5 questions.") as generer:
                resultat = hud._interroger_cours_depose("cours.pdf", b"%PDF-1.7\ncours")

            self.assertEqual(resultat, "Voici 5 questions.")
            chemin = Path(charger.call_args.args[0])
            self.assertEqual(chemin.parent, dossier)
            self.assertTrue(chemin.name.endswith("-cours.pdf"))
            self.assertEqual(chemin.read_bytes(), b"%PDF-1.7\ncours")
            generer.assert_called_once_with("Contenu du cours", "cours.pdf", 5)

    def test_refuse_un_nom_de_chemin_et_un_contenu_non_pdf(self):
        with tempfile.TemporaryDirectory() as temporaire, \
                patch.object(hud, "_DOSSIER_COURS", Path(temporaire)):
            for nom, contenu in (("../cours.pdf", b"%PDF-1.7"),
                                 ("cours.txt", b"%PDF-1.7"),
                                 ("cours.pdf", b"texte")):
                with self.subTest(nom=nom), self.assertRaises(ValueError):
                    hud._interroger_cours_depose(nom, contenu)
            self.assertEqual(list(Path(temporaire).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
