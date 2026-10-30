"""Mode doigts du HUD : seuls 5 bouts de doigts par main sortent du tracker, valides
de bout en bout, et ne vont qu'au HUD Stark."""
import queue
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy  # noqa: F401  (importe AVANT les stubs : numpy ne se recharge pas)

import hud
from core import gestes

ROOT = Path(__file__).resolve().parents[1]


def _tracker():
    """gestes/tracker.py vit dans le venv MediaPipe : stubs le temps de l'import seulement."""
    if "gestes.tracker" in sys.modules:
        return sys.modules["gestes.tracker"]
    stubs = {nom: types.ModuleType(nom) for nom in (
        "cv2", "requests", "mediapipe", "mediapipe.tasks", "mediapipe.tasks.python",
        "mediapipe.tasks.python.vision")}
    stubs["mediapipe"].tasks = stubs["mediapipe.tasks"]
    stubs["mediapipe.tasks"].python = stubs["mediapipe.tasks.python"]
    stubs["mediapipe.tasks.python"].vision = stubs["mediapipe.tasks.python.vision"]
    with mock.patch.dict(sys.modules, stubs):
        import gestes.tracker as tracker
    return tracker


T = _tracker()


def main(poignet_x=0.5, pouce=(0.4, 0.5), index=(0.5, 0.3), echelle=0.2):
    """21 points synthetiques : poignet, MCP du majeur a `echelle`, bouts reglables."""
    lm = [(poignet_x, 0.8)] * 21
    lm[T.MAJEUR_MCP] = (poignet_x, 0.8 - echelle)
    lm[T.POUCE_TIP], lm[T.INDEX_TIP] = pouce, index
    lm[T.MAJEUR_TIP], lm[T.ANN_TIP], lm[T.AURIC_TIP] = (0.55, 0.28), (0.6, 0.3), (0.65, 0.35)
    return lm


class TrackerTest(unittest.TestCase):
    def test_zone_centrale_ramenee_a_tout_l_ecran(self):
        lm = main(index=(0.1, 0.9), pouce=(0.5, 0.5))
        doigts = T.doigts_hud(lm, marge=0.10)
        self.assertEqual(len(doigts), 5)
        self.assertEqual(doigts[1], [0.0, 1.0])            # index dans le coin
        self.assertEqual(doigts[0], [0.5, 0.5])
        self.assertEqual(T.doigts_hud(main(index=(0.99, 0.01)))[1], [1.0, 0.0])   # borne

    def test_pincement_avec_hysteresis(self):
        p = T.Pincement(0.5)
        self.assertFalse(p.alimenter(0.6))
        self.assertTrue(p.alimenter(0.45))
        self.assertTrue(p.alimenter(0.6))                   # 0,6 < 0,675 : reste pince
        self.assertFalse(p.alimenter(0.7))

    def test_pincement_confirme_sur_deux_images(self):
        p = T.Pincement(0.03, 0.045, images=2)
        self.assertFalse(p.alimenter(0.02))                 # une seule image : tremblement
        self.assertFalse(p.alimenter(0.05))
        self.assertFalse(p.alimenter(0.02))
        self.assertTrue(p.alimenter(0.02))                  # deux images : pince
        self.assertTrue(p.alimenter(0.04))                  # sous le relache
        self.assertTrue(p.alimenter(0.05))
        self.assertFalse(p.alimenter(0.05))
        self.assertEqual((p.force(0.09, 0.09), p.force(0.01, 0.09)), (0.0, 1.0))

    def test_filtre_euro_lisse_le_tremblement_sans_trainer(self):
        f = T.FiltreEuro()
        sorties = [f.filtrer(0.5 + (0.004 if i % 2 else -0.004), i / 24) for i in range(48)]
        self.assertLess(max(sorties[24:]) - min(sorties[24:]), 0.003)    # tremblement ecrase
        g = T.FiltreEuro()
        for i in range(24):
            x = g.filtrer(i / 24, i / 24)                   # 1 ecran par seconde
        self.assertGreater(x, 23 / 24 - 0.08)               # suit le mouvement

    def test_viseur_fige_a_la_position_d_avant_le_pincement(self):
        v = T.Visee(retour=0.12, zone_morte=0.035, beta=50)
        for i in range(12):
            v.alimenter((0.5, 0.5), False, i / 24)
        v.alimenter((0.5, 0.52), False, 12 / 24)            # le geste tire la main
        fige = v.alimenter((0.5, 0.53), True, 13 / 24)
        self.assertAlmostEqual(fige[1], 0.5, places=2)
        self.assertEqual(v.alimenter((0.505, 0.525), True, 14 / 24), fige)  # reste fige
        libre = v.alimenter((0.7, 0.7), True, 15 / 24)                  # vrai deplacement
        self.assertGreater(libre[0], 0.55)

    def _main(self, poignet_x, pince=False, cote=None):
        lm = main(poignet_x=poignet_x)
        monde = [(0.0, 0.0, 0.0)] * 21
        monde[T.INDEX_TIP] = (0.01 if pince else 0.08, 0.0, 0.0)
        return {"lm": lm, "monde": monde, "cote": cote}

    def test_charge_utile_minimale_et_places_stables(self):
        suivi = T.SuiviMains({})
        charge = []
        for i in range(3):
            charge = T.mains_hud([self._main(0.8, pince=True), self._main(0.2)], suivi, i / 24)
        self.assertEqual([set(m) for m in charge], [{"doigts", "visee", "force", "pince", "cote"}] * 2)
        self.assertEqual([(m["cote"], m["pince"]) for m in charge], [(0, False), (1, True)])
        # la main de gauche disparait puis revient : chaque main garde sa place
        seule = T.mains_hud([self._main(0.79, pince=True)], suivi, 3 / 24)
        self.assertEqual(seule[0]["cote"], 1)
        retour = T.mains_hud([self._main(0.21), self._main(0.78, pince=True)], suivi, 4 / 24)
        self.assertEqual([(m["cote"], m["pince"]) for m in retour], [(0, False), (1, True)])

    def test_pincement_2d_si_pas_de_main_monde(self):
        suivi = T.SuiviMains({})
        lm = main(pouce=(0.5, 0.3), index=(0.5, 0.31))
        for i in range(3):
            charge = T.mains_hud([{"lm": lm, "monde": None, "cote": "Left"}], suivi, i / 24)
        self.assertTrue(charge[0]["pince"])


class RelaisTest(unittest.TestCase):
    valide = [{"doigts": [[0.1, 0.2]] * 5, "visee": [0.3, 0.4], "force": 1.0, "cote": 1, "pince": True}]

    def test_validation(self):
        self.assertEqual(gestes.valider_mains(self.valide), self.valide)
        self.assertEqual(gestes.valider_mains([]), [])
        ancien = gestes.valider_mains([{"doigts": [[0.1, 0.2]] * 5, "pince": True}])
        self.assertEqual(ancien[0]["visee"], [0.1, 0.2])        # viseur = index par defaut
        base = {"doigts": [[0.1, 0.2]] * 5}
        for faux in ([self.valide[0]] * 3, [{"doigts": [[0.1, 0.2]] * 4}],
                     [{"doigts": [[1.5, 0.2]] * 5}], [{"doigts": [["a", 0.2]] * 5}],
                     [{"doigts": [[0.1, 0.2, 0.3]] * 5}], "image", [None],
                     [dict(base, visee=[2, 0])], [dict(base, force=1.5)], [dict(base, force=True)],
                     [dict(base, cote=2)], [dict(base, cote=True)]):
            with self.subTest(faux=str(faux)[:40]):
                self.assertIsNone(gestes.valider_mains(faux))

    def test_relaye_au_hud_seulement_si_valide(self):
        with mock.patch.object(hud, "mains") as relais:
            gestes._traiter_mains(self.valide)
            gestes._traiter_mains([{"doigts": "x"}])
        relais.assert_called_once_with(self.valide)

    def test_seuls_les_hud_stark_recoivent_les_doigts(self):
        stark, classique = queue.Queue(), queue.Queue()
        with mock.patch.object(hud, "_CLIENTS", {stark, classique}), \
                mock.patch.object(hud, "_CLIENTS_STARK", {stark}):
            avant = len(hud._HISTORIQUE)
            hud.mains(self.valide)
        self.assertFalse(stark.empty())
        self.assertTrue(classique.empty())
        self.assertEqual(len(hud._HISTORIQUE), avant)       # jamais garde

    def test_bouton_doigts_du_hud(self):
        with mock.patch.object(gestes, "demarrer_doigts", return_value="Mode doigts activé.") as d, \
                mock.patch.object(gestes, "actif", return_value=True), \
                mock.patch.object(gestes, "arreter", return_value="coupé") as a:
            self.assertTrue(hud._appliquer_controle({"action": "doigts", "valeur": True})["ok"])
            self.assertTrue(hud._appliquer_controle({"action": "doigts", "valeur": False})["ok"])
        d.assert_called_once()
        a.assert_called_once()

    def test_tracker_lance_en_mode_doigts(self):
        doigts, normal = gestes._conf_tracker("t", "doigts"), gestes._conf_tracker("t")
        self.assertEqual((doigts["mode"], normal["mode"]), ("doigts", "gestes"))
        self.assertLess(doigts["confiance_detection"], 0.7)      # plus tolerant que les gestes
        self.assertEqual(normal["confiance_detection"],
                         float(gestes.reglage("gestes.confiance_detection", 0.7)))

    def test_le_python_du_tracker_n_herite_pas_de_l_interpreteur_de_jarvis(self):
        # PYTHONHOME (3.13) herite faisait planter le Python 3.11 du tracker au demarrage.
        with mock.patch.dict("os.environ", {"PYTHONHOME": "C:/py313", "PYTHONPATH": "x",
                                             "VIRTUAL_ENV": "C:/venv", "PATH": "C:/bin"}):
            env = gestes.environnement_isole(GESTES_CONF="{}")
        for variable in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV"):
            self.assertNotIn(variable, env)
        self.assertEqual((env["PATH"], env["GESTES_CONF"]), ("C:/bin", "{}"))
        source = (ROOT / "core" / "gestes.py").read_text(encoding="utf-8")
        self.assertNotIn("dict(os.environ", source)
        self.assertIn("env=environnement_isole()", source)                 # mode regard
        self.assertIn("environnement_isole(GESTES_CONF",
                      (ROOT / "scripts" / "gestes_calibrer.py").read_text(encoding="utf-8"))

    def test_page_branchee(self):
        page = (ROOT / "web" / "hud_stark.html").read_text(encoding="utf-8")
        self.assertIn('case "mains": recevoirMains(ev.v)', page)
        self.assertIn('{ action: "doigts", valeur: true }', page)
        self.assertIn("relacher(h, m)", page)                   # clic au relache
        self.assertIn('class: "viseur"', page)


class PlaylistsTest(unittest.TestCase):
    def test_identifiant_video_et_miniature(self):
        from tools import lecteur
        self.assertEqual(lecteur.id_video("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=3"), "dQw4w9WgXcQ")
        self.assertEqual(lecteur.id_video("https://youtu.be/dQw4w9WgXcQ"), "dQw4w9WgXcQ")
        self.assertIsNone(lecteur.id_video("lofi hip hop"))
        self.assertEqual(lecteur.miniature_recherche("https://youtu.be/dQw4w9WgXcQ"),
                         "https://i.ytimg.com/vi/dQw4w9WgXcQ/mqdefault.jpg")

    def test_recherche_resolue_une_fois_puis_gardee(self):
        import tempfile
        from tools import lecteur
        with tempfile.TemporaryDirectory() as dossier,                 mock.patch.object(lecteur, "FICHIER_MINIATURES", Path(dossier) / "m.json"),                 mock.patch.object(lecteur, "chercher", return_value=(
                    "Titre", "https://www.youtube.com/watch?v=abcdefghijk", "3:00")) as chercher:
            self.assertTrue(lecteur.miniature_recherche("Food Wars  opening").endswith("/abcdefghijk/mqdefault.jpg"))
            self.assertTrue(lecteur.miniature_recherche("food wars opening").endswith("/abcdefghijk/mqdefault.jpg"))
        chercher.assert_called_once()

    def test_titre_de_depart_spotify_valide(self):
        with mock.patch("tools.spotify.commander_hud_spotify", return_value={"ok": True}) as c:
            self.assertFalse(hud._commander_hud_spotify(
                {"action": "playlist", "playlist_id": "x", "valeur": "https://evil"})["ok"])
            self.assertTrue(hud._commander_hud_spotify(
                {"action": "playlist", "playlist_id": "x", "valeur": "spotify:track:abc123"})["ok"])
        c.assert_called_once()

    def test_pistes_spotify_refuse_un_identifiant_douteux(self):
        from tools import spotify
        with mock.patch.object(spotify, "_configure", return_value=True):
            self.assertFalse(spotify.pistes_playlist("../me/player")["ok"])


if __name__ == "__main__":
    unittest.main()
