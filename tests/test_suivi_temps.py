import csv
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import suivi_temps
from tools import time_tracker


class SuiviTempsTest(unittest.TestCase):
    def setUp(self):
        self.temporaire = tempfile.TemporaryDirectory()
        racine = Path(self.temporaire.name)
        self.db = racine / "suivi.sqlite"
        self.csv = racine / "heures.csv"
        self.patches = [
            patch.object(suivi_temps, "FICHIER_DB", self.db),
            patch.object(suivi_temps, "FICHIER_CSV", self.csv),
        ]
        for contexte in self.patches:
            contexte.start()

    def tearDown(self):
        for contexte in reversed(self.patches):
            contexte.stop()
        self.temporaire.cleanup()

    def test_suivi_client_puis_export_csv(self):
        debut = suivi_temps.demarrer("Client Atlas")
        self.assertFalse(debut["deja_active"])
        self.assertEqual(suivi_temps.session_active()["client"], "Client Atlas")
        chemin, nombre = suivi_temps.exporter_csv()
        self.assertEqual(nombre, 0)
        self.assertFalse(chemin.read_text(encoding="utf-8-sig").splitlines()[1:])

        terminee = suivi_temps.terminer()
        self.assertEqual(terminee["client"], "Client Atlas")
        chemin, nombre = suivi_temps.exporter_csv()
        with chemin.open(encoding="utf-8-sig", newline="") as fichier:
            lignes = list(csv.DictReader(fichier))
        self.assertEqual(nombre, 1)
        self.assertEqual(lignes[0]["client"], "Client Atlas")
        self.assertEqual(lignes[0]["heures"], "0.0")
        self.assertIsNone(suivi_temps.terminer())

    def test_n_ecrase_pas_une_session_active(self):
        suivi_temps.demarrer("Client A")
        autre = suivi_temps.demarrer("Client B")
        self.assertTrue(autre["deja_active"])
        self.assertEqual(autre["client"], "Client A")

    def test_refuse_client_vide_ou_trop_long(self):
        for client in ("", " " * 2, "X" * 161):
            with self.subTest(client=len(client)), self.assertRaises(ValueError):
                suivi_temps.demarrer(client)

    def test_terminer_exporte_apres_la_session(self):
        with patch.object(time_tracker, "demarrer",
                          return_value={"deja_active": False, "client": "Client A"}), \
                patch.object(time_tracker, "terminer", return_value={
                    "client": "Client A", "secondes": 3600}), \
                patch.object(time_tracker, "exporter_csv",
                             return_value=(Path("donnees/heures.csv"), 3)):
            resultat = time_tracker.terminer_suivi_temps()
        self.assertIn("60.0 minutes", resultat)
        self.assertIn("3 sessions", resultat)


if __name__ == "__main__":
    unittest.main()
