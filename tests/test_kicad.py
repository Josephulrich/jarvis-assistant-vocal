"""Pont KiCad : vrais symboles, vraies broches, fichier .kicad_sch valide verifie par KiCad."""
import tempfile
import unittest
from pathlib import Path

from core import kicad

NE555 = {"titre": "NE555 astable", "composants": [
    {"ref": "U1", "symbole": "Timer:NE555P", "valeur": "NE555"},
    {"ref": "R1", "symbole": "Device:R", "valeur": "1k"}, {"ref": "R2", "symbole": "Device:R", "valeur": "68k"},
    {"ref": "C3", "symbole": "Device:C", "valeur": "100nF"},
    {"ref": "C1", "symbole": "Device:C", "valeur": "10uF"}, {"ref": "C2", "symbole": "Device:C", "valeur": "10nF"},
    {"ref": "R3", "symbole": "Device:R", "valeur": "330"}, {"ref": "D1", "symbole": "Device:LED", "valeur": "Rouge"}],
    "connexions": {"+9V": ["U1.VCC", "U1.RST", "R1.1", "C3.1"], "GND": ["U1.GND", "C1.2", "C2.2", "C3.2", "D1.K"],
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

    def test_composants_regroupes_autour_de_leur_circuit(self):
        composants = {r: {"lib_id": lib, "broches": [{"numero": str(i), "nom": "", "unite": 0, "x": 0, "y": 0}
                                                     for i in range(n)]}
                      for r, lib, n in (("U1", "Timer:NE555P", 3), ("U2", "Regulator_Linear:LM7805", 3),
                                        ("R1", "Device:R", 2), ("C1", "Device:C", 2))}
        net_de = {("U1", "0", 0): "SORTIE", ("R1", "0", 0): "SORTIE", ("R1", "1", 0): "+5V",
                  ("U2", "0", 0): "+5V", ("C1", "0", 0): "+5V", ("C1", "1", 0): "GND"}
        blocs = kicad._blocs(composants, {}, net_de)
        self.assertEqual(list(blocs)[0], "U2")              # l'alimentation d'abord
        self.assertEqual(blocs["U1"], ["R1"])               # relie par un signal
        self.assertEqual(blocs["U2"], ["C1"])               # relie par le rail

    def test_ouvrir_lance_l_editeur_de_kicad(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d, \
                patch.object(kicad, "reglage", lambda c, v=None: True if c == "kicad.ouvrir" else v), \
                patch.object(kicad, "dossier_kicad", return_value=Path(d)), \
                patch.object(kicad.subprocess, "Popen") as popen:
            (Path(d) / "bin").mkdir()
            (Path(d) / "bin" / "eeschema.exe").write_text("")
            self.assertTrue(kicad.ouvrir("schema.kicad_sch"))
        self.assertTrue(popen.call_args.args[0][0].endswith("eeschema.exe"))

    def test_ouverture_desactivable(self):
        from unittest.mock import patch
        with patch.object(kicad, "reglage", lambda c, v=None: False), \
                patch.object(kicad.subprocess, "Popen") as popen:
            self.assertFalse(kicad.ouvrir("schema.kicad_sch"))
        popen.assert_not_called()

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
