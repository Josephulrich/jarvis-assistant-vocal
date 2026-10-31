"""Montages de reference : cablage juste par construction (0 erreur ERC dans KiCad) et
valeurs calculees exactement."""
import tempfile
import unittest

from core import circuits, kicad


class ValeursTest(unittest.TestCase):
    def test_555_astable_proche_de_la_frequence_demandee(self):
        _conception, details = circuits.ne555_astable(frequence=1, vcc=9)
        f = float(details[0].split("=")[-1].replace("Hz", "").replace(",", ".").strip())
        self.assertLess(abs(f - 1) / 1, 0.05)

    def test_parametres_absurdes_refuses(self):
        with self.assertRaises(circuits.ErreurCalcul):
            circuits.regulateur(vin=5, vout=5)
        with self.assertRaises(circuits.ErreurCalcul):
            circuits.concevoir("montage_inconnu")


@unittest.skipUnless(kicad.disponible(), "KiCad n'est pas installe sur ce poste")
class MontagesKicadTest(unittest.TestCase):
    def test_chaque_montage_passe_l_erc_de_kicad(self):
        cas = [("ne555_astable", {"frequence": 1, "vcc": 9}), ("ne555_monostable", {"duree": 5}),
               ("led", {"vcc": 5}), ("diviseur", {"vin": 12, "sorties": [5, 3.3]}),
               ("regulateur", {"vin": 12, "vout": 5}), ("regulateur", {"vin": 5, "vout": 3.3}),
               ("transistor_interrupteur", {"vcc": 12, "courant_charge_ma": 200})]
        with tempfile.TemporaryDirectory() as d:
            for nom, parametres in cas:
                with self.subTest(montage=nom, parametres=parametres):
                    conception, _details = circuits.concevoir(nom, parametres)
                    chemin, _infos = kicad.compiler(conception, d)
                    self.assertEqual(kicad.erc(chemin)[0], [])


if __name__ == "__main__":
    unittest.main()
