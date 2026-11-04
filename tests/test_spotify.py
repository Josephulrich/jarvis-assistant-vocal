"""Tests unitaires pour les outils Spotify (y compris creer_playlist)."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from core import registre
from tools import spotify


class SpotifyOutilsTests(unittest.TestCase):
    def setUp(self):
        registre.annuler_confirme()

    def tearDown(self):
        registre.annuler_confirme()

    def test_creer_playlist_sans_config(self):
        # Sans Spotify : playlist locale (fichier temporaire, jamais les vraies playlists)
        import tempfile
        from pathlib import Path
        from tools import lecteur
        with tempfile.TemporaryDirectory() as dossier,                 patch.object(lecteur, "FICHIER_PLAYLISTS", Path(dossier) / "p.json"),                 patch.object(lecteur, "lire_playlist"), patch("tools.spotify._proposer_morceaux", return_value=[]), patch("tools.spotify._configure", return_value=False):
            res = spotify.creer_playlist(nom="Test", morceaux=["Track 1"])
            self.assertIn("playlist locale", res)
            self.assertEqual([t["recherche"] for t in lecteur.playlists_locales()[-1]["pistes"]], ["Track 1"])

    def test_creer_playlist_sans_morceaux(self):
        with patch("tools.spotify._configure", return_value=True), \
             patch("tools.spotify._proposer_morceaux", return_value=[]), \
             patch("tools.spotify._chercher_morceaux_par_theme", return_value=[]):
            res = spotify.creer_playlist(nom="Test", morceaux=[])
            self.assertIn("trouver de morceaux", res)

    def test_creer_playlist_succes(self):
        fake_me = {"id": "user123", "display_name": "Joseph"}
        fake_create_resp = SimpleNamespace(
            status_code=201,
            raise_for_status=lambda: None,
            json=lambda: {"id": "playlist_abc123", "name": "Top Openings Anime"},
        )
        fake_add_resp = SimpleNamespace(
            status_code=201,
            raise_for_status=lambda: None,
            json=lambda: {"snapshot_id": "snap123"},
        )

        with patch("tools.spotify._configure", return_value=True), \
             patch("tools.spotify._h", return_value={"Authorization": "Bearer fake"}), \
             patch("tools.spotify._me", return_value=fake_me), \
             patch("tools.spotify._chercher_uri", side_effect=lambda t, a="": f"spotify:track:{t}"), \
             patch("requests.post", side_effect=[fake_create_resp, fake_add_resp]) as mock_post:

            morceaux = [
                "Unravel - TK from Ling Tosite Sigure",
                "Gurenge - LiSA",
                "Silhouette - KANA-BOON",
            ]
            res = spotify.creer_playlist(nom="Top Openings Anime", morceaux=morceaux)

            self.assertIn("J'ai créé la playlist « Top Openings Anime » sur Spotify avec 3 morceaux.", res)
            self.assertEqual(mock_post.call_count, 2)

    def test_creer_playlist_avec_morceaux_introuvables(self):
        fake_me = {"id": "user123"}
        fake_create_resp = SimpleNamespace(
            status_code=201,
            raise_for_status=lambda: None,
            json=lambda: {"id": "playlist_abc123"},
        )
        fake_add_resp = SimpleNamespace(
            status_code=201,
            raise_for_status=lambda: None,
            json=lambda: {},
        )

        def mock_chercher(titre, artiste=""):
            if "introuvable" in titre.lower():
                return None
            return f"spotify:track:{titre}"

        with patch("tools.spotify._configure", return_value=True), \
             patch("tools.spotify._h", return_value={"Authorization": "Bearer fake"}), \
             patch("tools.spotify._me", return_value=fake_me), \
             patch("tools.spotify._chercher_uri", side_effect=mock_chercher), \
             patch("requests.post", side_effect=[fake_create_resp, fake_add_resp]):

            morceaux = ["Track Valide", "Titre Introuvable"]
            res = spotify.creer_playlist(nom="Mix", morceaux=morceaux)

            self.assertIn("J'ai créé la playlist « Mix » sur Spotify avec 1 morceau.", res)
            self.assertIn("Non trouvés : Titre Introuvable", res)


if __name__ == "__main__":
    unittest.main()

