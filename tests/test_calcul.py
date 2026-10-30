"""Calcul d'ingenieur exact : unites, notation francaise, refus clairs, aucune execution de code."""
import unittest

from core import registre
from core.calcul import ErreurCalcul, calculer, formater_nombre, normaliser

registre.charger_outils()


class CalculTest(unittest.TestCase):
    def assertCalcul(self, expression, attendu, unite=""):
        self.assertEqual(calculer(expression, unite)["texte"], attendu)

    def test_cas_d_ingenieur(self):
        self.assertCalcul("2 * 15 m * 10 A * 0,0175 Ω*mm²/m / 2,5 mm²", "2,1 V", "V")
        self.assertCalcul("2000 W / 230 V", "8,696 A")          # pas (2000 W / 230) * V
        self.assertCalcul("230 V / 16 A", "14,38 Ω")
        self.assertCalcul("9,81 m/s² * 75 kg", "735,8 N")
        self.assertCalcul("0,5 * 1200 kg * (27,8 m/s)²", "463,7 kJ")
        self.assertCalcul("12 V * 2,5 A * 3 h", "90 Wh")

    def test_conversions(self):
        self.assertCalcul("3 inch", "76,2 mm", "mm")
        self.assertCalcul("90 km/h", "25 m/s", "m/s")
        self.assertCalcul("1,5e3 W * 2 h", "3 kWh", "kWh")

    def test_racine_pourcentage_monnaie(self):
        self.assertCalcul("√2", "1,414")
        self.assertCalcul("√(2) * 230 V", "325,3 V")
        self.assertCalcul("20 % * 150 €", "30 EUR")

    def test_incoherences_signalees_pas_inventees(self):
        for expression in ("1 m + 2 s", "100 € + 20 $"):
            with self.subTest(expression=expression), self.assertRaises(ErreurCalcul) as e:
                calculer(expression)
            self.assertIn("incompatibles", str(e.exception))
        with self.assertRaises(ErreurCalcul):
            calculer("3 m", "kg")
        with self.assertRaisesRegex(ErreurCalcul, "zero"):
            calculer("1/0")

    def test_aucune_execution_de_code_ni_calcul_sans_fin(self):
        for piege in ("__import__('os').system('dir')", "open('x')", "10**10**10",
                      "2 ** 1000", "2 ** x", "x" * 400, ""):
            with self.subTest(piege=piege[:30]), self.assertRaises(ErreurCalcul):
                calculer(piege)

    def test_formatage_francais(self):
        self.assertEqual(formater_nombre(1234567.0), "1 235 000")
        self.assertEqual(formater_nombre(0.5), "0,5")
        self.assertEqual(formater_nombre(3.0), "3")
        self.assertEqual(formater_nombre(6.02214076e23), "6,022 × 10^23")
        self.assertEqual(normaliser("2,5 mm² × 3"), "(2.5 mm**2) * 3")


class OutilCalculTest(unittest.TestCase):
    def test_outil_sur_et_partageable(self):
        self.assertEqual(registre.niveau("calculer"), "N1")
        self.assertIn("calculer", {o.nom for o in registre.exposes_mcp()})

    def test_reponse_et_erreur_lisibles(self):
        o = registre.get("calculer")
        self.assertIn("8,696 A", o.fonction(expression="2000 W / 230 V"))
        self.assertTrue(o.fonction(expression="1 m + 2 s").startswith("Calcul impossible"))

    def test_routage_des_questions_de_calcul(self):
        from core.routage_intentions import modules_pour_phrase
        for phrase in ("Quelle chute de tension sur 15 mètres en 2,5 ?",
                       "Convertis 3 pouces en millimètres",
                       "Combien fait 2000 watts divisé par 230 volts ?"):
            with self.subTest(phrase=phrase):
                self.assertIn("calcul", modules_pour_phrase(phrase))


if __name__ == "__main__":
    unittest.main()
