"""Tests unitaires pour l'exécuteur de scripts Python (tools/script_runner.py)."""
import time
import unittest
from pathlib import Path

from core import registre
from tools import script_runner


class ScriptRunnerTests(unittest.TestCase):
    def setUp(self):
        registre.annuler_confirme()

    def tearDown(self):
        registre.annuler_confirme()

    def test_code_vide(self):
        res = script_runner.executer_script_python(code="", description="Test vide")
        self.assertIn("Aucun code Python fourni", res)

    def test_execution_synchrone_succes(self):
        code = "print('Bonjour depuis le script test')"
        res = script_runner.executer_script_python(code=code, description="Test synchrone", arriere_plan=False)
        self.assertIn("Script terminé avec succès", res)
        self.assertIn("Bonjour depuis le script test", res)

    def test_execution_synchrone_erreur(self):
        code = "raise RuntimeError('Erreur de test voulue')"
        res = script_runner.executer_script_python(code=code, description="Test erreur", arriere_plan=False)
        self.assertIn("Le script a échoué avec l'erreur", res)
        self.assertIn("RuntimeError", res)

    def test_execution_arriere_plan(self):
        code = "import time\ntime.sleep(0.1)\nprint('Fin arriere plan')"
        res = script_runner.executer_script_python(code=code, description="Test fond", arriere_plan=True)
        self.assertIn("J'ai lancé le script en tâche de fond", res)
        # Laisser le thread s'exécuter un instant
        time.sleep(0.3)


if __name__ == "__main__":
    unittest.main()

