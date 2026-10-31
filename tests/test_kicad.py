"""Pont KiCad : vrais symboles, vraies broches, fichier .kicad_sch valide verifie par KiCad."""
import tempfile
import unittest
from pathlib import Path

from core import kicad

NE555 = {"titre": "NE555 astable", "composants": [
    {"ref": "U1", "symbole": "Timer:NE555P", "valeur": "NE555"},
    {"ref": "R1", "symbole": "Device:R", "valeur": "1k"}, {"ref": "R2", "symbole": "Device:R", "valeur": "68k"},
    {"ref": "C1", "symbole": "Device:C", "valeur": "10uF"}, {"ref": "C2", "symbole": "Device:C", "valeur": "10nF"},
    {"ref": "R3", "symbole": "Device:R", "valeur": "330"}, {"ref": "D1", "symbole": "Device:LED", "valeur": "Rouge"}],
    "connexions": {"+9V": ["U1.VCC", "U1.RST", "R1.1"], "GND": ["U1.GND", "C1.2", "C2.2", "D1.K"],
                   "DIS": ["U1.DISCH", "R1.2", "R2.1"], "THR": ["U1.THRES", "U1.TRIG", "R2.2", "C1.1"],
                   "CTRL": ["U1.CONT", "C2.1"], "SORTIE": ["U1.OUT", "R3.1"], "LED_A": ["R3.2", "D1.A"]}}


class SexprTest(unittest.TestCase):
    def test_aller_retour(self):
        texte = '(kicad_sch (version 20250114) (title_block (title "Le \\"555\\"")) (at 1.27 -2.54 90))'
        arbre = kicad.lire_sexpr(texte)
        self.assertEqual(arbre[2][1][1], 'Le "555"')
        self.assertEqual(kicad.lire_sexpr(kicad.ecrire_sexpr(arbre)), arbre)


@unittest.skipUnless(kicad.disponible(), "KiCad n'est pas installe sur ce poste")
class PontKicadTest(unittest.TestCase):
    def test_vraies_broches_du_ne555(self):
        noms = {p["nom"] for p in kicad.broches("Timer:NE555P")}
        self.assertTrue({"TRIG", "THRES", "DISCH", "VCC", "GND"} <= noms)
        self.assertIn("Timer:NE555P", [n for n, _d in kicad.chercher_symboles("NE555")])

    def test_broche_inventee_refusee_avec_les_vraies(self):
        conception = {"composants": [{"ref": "U1", "symbole": "Timer:NE555P"}], "connexions": {"X": ["U1.RESET"]}}
        with tempfile.TemporaryDirectory() as d, self.assertRaises(kicad.ErreurKicad) as e:
            kicad.compiler(conception, d)
        self.assertIn("TRIG", str(e.exception))                # la liste des vraies broches

    def test_ne555_compile_verifie_par_kicad_et_exporte(self):
        with tempfile.TemporaryDirectory() as d:
            chemin, infos = kicad.compiler(NE555, d)
            erreurs, _avertissements = kicad.erc(chemin)
            svg = kicad.exporter_svg(chemin, d, infos["cadre"])
            self.assertEqual(erreurs, [])
            self.assertTrue(Path(svg).stat().st_size > 1000)
            self.assertIn("viewBox", Path(svg).read_text(encoding="utf-8")[:2000])

    def test_revue_refuse_broche_oubliee_net_isole_et_court_circuit(self):
        conception = {"composants": [{"ref": "U1", "symbole": "Timer:NE555P"},
                                     {"ref": "R1", "symbole": "Device:R"}, {"ref": "R2", "symbole": "Device:R"}],
                      "connexions": {"+9V": ["U1.VCC", "R1.1", "R1.2"], "GND": ["U1.GND"], "X": ["R2.1"]}}
        with tempfile.TemporaryDirectory() as d, self.assertRaises(kicad.ErreurKicad) as e:
            kicad.compiler(conception, d)
        message = str(e.exception)
        self.assertIn("U1.TRIG", message)                       # broche oubliee
        self.assertIn("court-circuite", message)                # R1 sur un seul net
        self.assertIn("n'a qu'une broche", message)             # GND et X
        conception["non_connectees"] = ["U1.TRIG"]               # declaree : plus signalee
        with tempfile.TemporaryDirectory() as d, self.assertRaises(kicad.ErreurKicad) as e:
            kicad.compiler(conception, d)
        self.assertNotIn("U1.TRIG", str(e.exception))

    def test_atelier_calcule_exactement(self):
        atelier = kicad.AtelierKicad(tempfile.gettempdir())
        self.assertIn("Hz", atelier.appeler("calculer", {"expression": "1.44 / ((1 kohm + 2 * 68 kohm) * 10 uF)",
                                                         "unite": "Hz"}))

    def test_atelier_rend_les_erreurs_au_modele(self):
        with tempfile.TemporaryDirectory() as d:
            atelier = kicad.AtelierKicad(d)
            self.assertIn("OK : schema verifie par KiCad", atelier.appeler("compiler_schema", {"conception": NE555}))
            self.assertIn("ERREUR", atelier.appeler("broches_symbole", {"symbole": "Timer:NEXISTEPAS"}))


if __name__ == "__main__":
    unittest.main()
