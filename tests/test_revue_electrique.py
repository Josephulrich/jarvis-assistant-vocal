"""Les fautes qu'un ERC laisse passer : LED, roue libre, polarites, demarrage du circuit."""
import unittest

from core.revue_electrique import est_masse, est_positif, tension, verifier


def composant(lib_id, *broches):
    return {"lib_id": lib_id, "broches": [
        {"numero": n, "nom": nom, "type": t, "unite": 0} for n, nom, t in broches]}


R = ("Device:R", ("1", "~", "passive"), ("2", "~", "passive"))
LED = ("Device:LED", ("1", "K", "passive"), ("2", "A", "passive"))
DIODE = ("Device:D", ("1", "K", "passive"), ("2", "A", "passive"))
CAP = ("Device:C", ("1", "~", "passive"), ("2", "~", "passive"))
POLAR = ("Device:C_Polarized", ("1", "", "passive"), ("2", "", "passive"))
NPN = ("Transistor_BJT:Q_NPN_BCE", ("1", "B", "input"), ("2", "C", "passive"), ("3", "E", "passive"))
RELAIS = ("Relay:G5V-1", ("1", "A1", "passive"), ("2", "A2", "passive"))
ESP = ("RF_Module:ESP32-WROOM-32", ("1", "GND", "power_in"), ("2", "VDD", "power_in"),
       ("3", "EN", "input"), ("4", "IO2", "bidirectional"))
REG = ("Regulator_Linear:AMS1117-3.3", ("1", "GND", "power_in"), ("2", "VO", "power_out"),
       ("3", "VI", "power_in"))
L7805 = ("Regulator_Linear:LM7805_TO220", ("1", "VI", "power_in"), ("2", "GND", "power_in"),
         ("3", "VO", "power_out"))
SONDE = ("Sensor_Temperature:DS18B20", ("1", "GND", "power_in"), ("2", "DQ", "bidirectional"),
         ("3", "V_{DD}", "power_in"))


def revue(pieces, nets, libres=()):
    composants = {ref: composant(*p) for ref, p in pieces.items()}
    net_de = {}
    for net, broches in nets.items():
        for rb in broches:
            ref, numero = rb.split(".")
            net_de[(ref, numero, 0)] = net
    return " | ".join(verifier(composants, net_de, libres))


class RailsTests(unittest.TestCase):
    def test_tensions_lues_dans_les_noms(self):
        self.assertEqual(tension("+3V3"), 3.3)
        self.assertEqual(tension("+12V"), 12)
        self.assertEqual(tension("-5V"), -5)
        self.assertEqual(tension("GND"), 0)
        self.assertIsNone(tension("SORTIE"))

    def test_classement(self):
        self.assertTrue(est_positif("VCC"))
        self.assertTrue(est_masse("AGND"))
        self.assertFalse(est_positif("GND"))


class LedTests(unittest.TestCase):
    def test_led_a_l_envers_du_vrai_schema(self):
        texte = revue({"R1": R, "D2": LED}, {"+5V": ["R1.1"], "N": ["R1.2", "D2.1"], "GND": ["D2.2"]})
        self.assertIn("D2 (LED) est a l'envers", texte)

    def test_led_correcte(self):
        self.assertEqual(revue({"R1": R, "D2": LED},
                               {"+5V": ["R1.1"], "N": ["R1.2", "D2.2"], "GND": ["D2.1"]}), "")

    def test_led_sans_resistance(self):
        self.assertIn("resistance en serie", revue({"D1": LED}, {"+5V": ["D1.2"], "GND": ["D1.1"]}))


class RoueLibreTests(unittest.TestCase):
    PIECES = {"K1": RELAIS, "D1": DIODE}

    def test_diode_a_l_envers_du_vrai_schema(self):
        texte = revue(self.PIECES, {"+5V": ["K1.1", "D1.2"], "CMD": ["K1.2", "D1.1"]})
        self.assertIn("D1 (roue libre) est a l'envers", texte)

    def test_diode_correcte(self):
        self.assertEqual(revue(self.PIECES, {"+5V": ["K1.1", "D1.1"], "CMD": ["K1.2", "D1.2"]}), "")

    def test_relais_sans_diode(self):
        self.assertIn("pas de diode de roue libre",
                      revue({"K1": RELAIS}, {"+5V": ["K1.1"], "CMD": ["K1.2"]}))

    def test_bobine_illisible_pas_de_fausse_alerte(self):
        relais = ("Relay:Autre", ("1", "COM", "passive"), ("2", "NO", "passive"))
        self.assertEqual(revue({"K1": relais}, {"+5V": ["K1.1"], "CMD": ["K1.2"]}), "")

    def test_diode_en_court_circuit(self):
        self.assertIn("court-circuite l'alimentation",
                      revue({"D1": DIODE}, {"+5V": ["D1.2"], "GND": ["D1.1"]}))


class PolaritesTests(unittest.TestCase):
    def test_condensateur_polarise_inverse(self):
        self.assertIn("a l'envers", revue({"C1": POLAR}, {"GND": ["C1.1"], "+5V": ["C1.2"]}))

    def test_condensateur_polarise_correct(self):
        self.assertEqual(revue({"C1": POLAR}, {"+5V": ["C1.1"], "GND": ["C1.2"]}), "")

    def test_npn_emetteur_au_plus(self):
        self.assertIn("a l'envers", revue({"Q1": NPN}, {"+5V": ["Q1.3"], "S": ["Q1.2"]}))

    def test_base_sans_resistance(self):
        texte = revue({"U1": ESP, "Q1": NPN, "C1": CAP}, {
            "+3V3": ["U1.2", "C1.1"], "GND": ["U1.1", "Q1.3", "C1.2"], "IO": ["U1.4", "Q1.1"]})
        self.assertIn("base de Q1", texte)


class RegulateursTests(unittest.TestCase):
    def test_regulateur_a_l_envers(self):
        texte = revue({"U1": L7805, "C1": CAP, "C2": CAP}, {
            "+5V": ["U1.1", "C1.1"], "+12V": ["U1.3", "C2.1"], "GND": ["U1.2", "C1.2", "C2.2"]})
        self.assertIn("doit etre au-dessus", texte)
        self.assertIn("sort 5 V", texte)

    def test_regulateur_correct(self):
        self.assertEqual(revue({"U1": L7805, "C1": CAP, "C2": CAP}, {
            "+12V": ["U1.1", "C1.1"], "+5V": ["U1.3", "C2.1"], "GND": ["U1.2", "C1.2", "C2.2"]}), "")

    def test_ams1117_lu_depuis_son_nom(self):
        self.assertIn("sort 3.3 V", revue({"U1": REG, "C1": CAP, "C2": CAP}, {
            "+12V": ["U1.3", "C1.1"], "+5V": ["U1.2", "C2.1"], "GND": ["U1.1", "C1.2", "C2.2"]}))


class CircuitsIntegresTests(unittest.TestCase):
    def test_esp32_en_5v(self):
        self.assertIn("3.6 V au maximum", revue({"U1": ESP, "C1": CAP}, {
            "+5V": ["U1.2", "C1.1"], "GND": ["U1.1", "C1.2"], "A": ["U1.3"], "B": ["U1.4"]}))

    def test_en_de_l_esp32_en_l_air(self):
        texte = revue({"U1": ESP, "C1": CAP}, {"+3V3": ["U1.2", "C1.1"], "GND": ["U1.1", "C1.2"]},
                      libres=("U1.EN",))
        self.assertIn("U1.EN est laissee en l'air", texte)

    def test_en_en_l_air_declaree_par_son_numero(self):
        texte = revue({"U1": ESP, "C1": CAP}, {"+3V3": ["U1.2", "C1.1"], "GND": ["U1.1", "C1.2"]},
                      libres=("U1.3",))
        self.assertIn("U1.EN est laissee en l'air", texte)

    def test_absence_de_decouplage(self):
        self.assertIn("decouplage", revue({"U1": ESP}, {"+3V3": ["U1.2"], "GND": ["U1.1"]}))

    def test_bus_sans_tirage(self):
        texte = revue({"U3": SONDE, "C1": CAP}, {
            "+3V3": ["U3.3", "C1.1"], "GND": ["U3.1", "C1.2"], "ONEWIRE": ["U3.2"]})
        self.assertIn("resistance de tirage", texte)

    def test_bus_avec_tirage(self):
        self.assertEqual(revue({"U3": SONDE, "C1": CAP, "R1": R}, {
            "+3V3": ["U3.3", "C1.1", "R1.1"], "GND": ["U3.1", "C1.2"], "ONEWIRE": ["U3.2", "R1.2"]}), "")


if __name__ == "__main__":
    unittest.main()
