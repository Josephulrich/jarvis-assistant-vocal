"""HUD Stark : servi a la racine, HUD classique conserve, vues ouvertes dans le HUD."""
import json
import queue
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import hud

ROOT = Path(__file__).resolve().parents[1]


class ServeurTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.serveur = hud._Serveur(("127.0.0.1", 0), hud._Poignee)
        threading.Thread(target=cls.serveur.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.serveur.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.serveur.shutdown()
        cls.serveur.server_close()

    def _get(self, chemin):
        try:
            with urllib.request.urlopen(self.base + chemin, timeout=5) as rep:
                return rep.status, dict(rep.headers), rep.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), ""

    def test_racine_sert_le_hud_stark_par_defaut(self):
        with mock.patch("core.config.reglage", lambda c, d=None: d):
            statut, entetes, corps = self._get("/")
        self.assertEqual(statut, 200)
        self.assertIn('id="reacteurSvg"', corps)
        self.assertIn("<title>JARVIS · Console</title>", corps)   # retrouve par mettre_au_premier_plan

    def test_hud_classique_toujours_disponible(self):
        statut, _, corps = self._get("/classique")
        self.assertEqual(statut, 200)
        self.assertNotIn('id="reacteurSvg"', corps)
        with mock.patch("core.config.reglage",
                        lambda c, d=None: "classique" if c == "hud.interface" else d):
            self.assertNotIn('id="reacteurSvg"', self._get("/")[2])

    def test_encadrement_limite_a_la_meme_origine(self):
        for chemin in ("/", "/classique", "/cad"):
            with self.subTest(chemin=chemin):
                self.assertEqual(self._get(chemin)[1].get("X-Frame-Options"), "SAMEORIGIN")

    def test_projets_pour_le_panneau(self):
        with mock.patch("core.projets.charger", return_value={
                "drone": {"nom": "Drone", "statut": "en cours", "maj": "2026-10-30",
                          "etapes": [{"texte": "chassis", "fait": True},
                                     {"texte": "souder", "fait": False}]},
                "vieux": {"nom": "Vieux", "statut": "termine", "maj": "2026-01-01", "etapes": []}}):
            statut, _, corps = self._get("/api/projets")
        donnees = json.loads(corps)
        self.assertEqual(statut, 200)
        self.assertEqual(donnees["projets"], [{"nom": "Drone", "statut": "en cours", "maj": "2026-10-30",
                                               "suite": "souder", "avance": 0.5}])


class AfficherDansHudTest(unittest.TestCase):
    def tearDown(self):
        hud._CLIENTS_STARK.clear()

    def test_sans_hud_stark_l_outil_garde_sa_fenetre(self):
        hud._CLIENTS_STARK.clear()
        with mock.patch.object(hud, "_diffuser") as diffuser:
            self.assertFalse(hud.afficher_dans_hud("cao"))
        diffuser.assert_not_called()

    def test_avec_hud_stark_la_vue_s_ouvre_dedans(self):
        hud._CLIENTS_STARK.add(queue.Queue())
        with mock.patch.object(hud, "_diffuser") as diffuser:
            self.assertTrue(hud.afficher_dans_hud("cao"))
            self.assertFalse(hud.afficher_dans_hud("../etc"))       # vue inconnue refusee
        diffuser.assert_called_once_with({"t": "fenetre", "v": "cao"})

    def test_les_outils_essaient_d_abord_le_hud(self):
        for fichier, vue in (("cad.py", "cao"), ("images.py", "images"),
                             ("quotidien.py", "quotidien"), ("schema_electronique.py", "schema")):
            with self.subTest(outil=fichier):
                source = (ROOT / "tools" / fichier).read_text(encoding="utf-8")
                self.assertIn(f'hud.afficher_dans_hud("{vue}")', source)


class PageTest(unittest.TestCase):
    page = (ROOT / "web" / "hud_stark.html").read_text(encoding="utf-8")

    def test_branche_sur_les_routes_du_serveur(self):
        for route in ('"/flux?interface=stark"', '"/api/message"', "/api/document?nom=",
                      '"/api/controle"', '"/api/confirmation_cloud"', '"/api/projets"'):
            self.assertIn(route, self.page)
        self.assertIn('"X-Jarvis-HUD": "1"', self.page)

    def test_traite_les_evenements_du_hud(self):
        for evenement in ("etat", "niveau", "config", "vous", "jarvis", "outil", "routage",
                          "budget", "hermes", "confirmation", "confirmation_cloud",
                          "telemetrie", "micro", "focus", "lecture", "fenetre"):
            self.assertIn(f'case "{evenement}":', self.page)

    def test_fenetres_pour_chaque_vue(self):
        for vue in hud.VUES_HUD:
            self.assertIn(f"{vue}: {{", self.page)


if __name__ == "__main__":
    unittest.main()
