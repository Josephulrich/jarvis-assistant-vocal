"""Polices du HUD : servies en local, et seulement elles (aucun autre fichier du projet)."""
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import hud

ROOT = Path(__file__).resolve().parents[1]


class PolicesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.serveur = hud._Serveur(("127.0.0.1", 0), hud._Poignee)
        threading.Thread(target=cls.serveur.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.serveur.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.serveur.shutdown()
        cls.serveur.server_close()

    def _statut(self, chemin):
        try:
            with urllib.request.urlopen(self.base + chemin, timeout=5) as rep:
                return rep.status, rep.headers.get("Content-Type"), rep.read()
        except urllib.error.HTTPError as e:
            return e.code, None, b""

    def test_polices_servies(self):
        for nom in ("Geist.woff2", "GeistMono.woff2", "Orbitron.woff2", "Rajdhani-600.woff2",
                    "ShareTechMono-400.woff2"):
            statut, type_, corps = self._statut(f"/web/polices/{nom}")
            self.assertEqual(statut, 200, nom)
            self.assertEqual(type_, "font/woff2")
            self.assertTrue(corps.startswith(b"wOF2"), nom)

    def test_aucun_autre_fichier(self):
        for chemin in ("/web/polices/LICENCE-OFL.txt", "/web/polices/../../config.yaml",
                       "/config.yaml", "/web/panneau.html", "/hud.py"):
            self.assertEqual(self._statut(chemin)[0], 404, chemin)

    def test_les_pages_referencent_les_polices_embarquees(self):
        pages = [(ROOT / "hud.html").read_text(encoding="utf-8"),
                 (ROOT / "web" / "hud_stark.html").read_text(encoding="utf-8")]
        for chemin in hud._POLICES:
            self.assertTrue(any(f'url("{chemin.lstrip("/")}")' in p for p in pages), chemin)
            self.assertTrue(hud._POLICES[chemin].is_file(), chemin)
        for page in pages:
            self.assertNotIn("https://", page)  # rien a charger depuis internet


if __name__ == "__main__":
    unittest.main()
