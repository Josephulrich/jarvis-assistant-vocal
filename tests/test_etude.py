import json
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import etude


class EtudeTest(unittest.TestCase):
    def test_genere_exactement_le_nombre_demande_en_local(self):
        questions = [f"Question {i} ?" for i in range(1, 6)]
        chemin = Path("cours.pdf")
        with patch.object(etude, "_charger", return_value=("Les cellules...", chemin, "")), \
                patch.object(etude, "reglage", side_effect=lambda cle, defaut=None: defaut), \
                patch.object(etude, "discuter", return_value=json.dumps({
                    "questions": questions})) as discuter:
            resultat = etude.interroger_cours("cours.pdf", 5)

        self.assertIn("5 questions sur cours.pdf", resultat)
        self.assertIn("5. Question 5 ?", resultat)
        self.assertTrue(discuter.call_args.kwargs["format_json"])
        self.assertIn("Les cellules...", discuter.call_args.args[1])

    def test_signale_un_resultat_incomplet(self):
        with patch.object(etude, "_charger", return_value=("Cours", Path("cours.pdf"), "")), \
                patch.object(etude, "discuter", return_value='{"questions":["Une ?"]}'):
            resultat = etude.interroger_cours("cours.pdf", 2)
        self.assertIn("nombre de questions demandé", resultat)

    def test_document_absent_est_signale_sans_appel_modele(self):
        with patch.object(etude, "_charger", return_value=("", None, "Document absent")), \
                patch.object(etude, "discuter") as discuter:
            self.assertEqual(etude.interroger_cours("absent.pdf"), "Document absent")
        discuter.assert_not_called()


if __name__ == "__main__":
    unittest.main()
