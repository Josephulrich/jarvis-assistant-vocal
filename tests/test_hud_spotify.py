"""Tests hors réseau du lecteur Spotify intégré au HUD."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import hud
from core import registre
from tools import spotify


class HudSpotifyTests(unittest.TestCase):
    def setUp(self):
        registre.annuler_confirme()

    def tearDown(self):
        registre.annuler_confirme()

    def test_commande_favori_est_validee_et_transmise(self):
        attendu = {"ok": True, "message": "Playlist ajoutée aux favoris du HUD."}
        with patch("tools.spotify.commander_hud_spotify", return_value=attendu) as commander:
            resultat = hud._commander_hud_spotify({
                "action": "favori", "playlist_id": "playlist-1", "valeur": True,
            })

        self.assertEqual(resultat, attendu)
        commander.assert_called_once_with(
            "favori", playlist_id="playlist-1", appareil_id="", valeur=True)

    def test_volume_hors_limites_est_refuse_avant_appel_spotify(self):
        with patch("tools.spotify.commander_hud_spotify") as commander:
            resultat = hud._commander_hud_spotify({
                "action": "volume", "valeur": 101,
            })

        self.assertFalse(resultat["ok"])
        self.assertIn("Volume invalide", resultat["message"])
        commander.assert_not_called()

    def test_format_lecteur_ne_renvoie_que_les_informations_publiques(self):
        reponse = SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {"devices": [{"id": "device-1", "name": "Salon",
                                       "type": "Speaker", "is_active": True}]},
        )
        with patch("tools.spotify._configure", return_value=True), \
                patch("tools.spotify._favoris_hud", return_value=["playlist-1"]), \
                patch("tools.spotify._etat_lecture", return_value={
                    "is_playing": True,
                    "item": {
                        "name": "Titre test",
                        "artists": [{"name": "Artiste"}],
                        "album": {"name": "Album", "images": [{"url": "https://i.scdn.co/test"}]},
                        "duration_ms": 180000,
                    },
                    "progress_ms": 45000,
                    "device": {"id": "device-1", "name": "Salon",
                               "volume_percent": 42},
                    "context": {"uri": "spotify:playlist:playlist-1"},
                }), \
                patch("tools.spotify._h", return_value={}),                 patch("tools.spotify.requests.get", return_value=reponse):
            etat = spotify.etat_hud_spotify()

        self.assertTrue(etat["configure"])
        self.assertEqual(etat["lecture"]["titre"], "Titre test")
        self.assertEqual(etat["lecture"]["playlist_id"], "playlist-1")
        self.assertEqual(etat["lecture"]["volume"], 42)
        self.assertEqual(etat["appareils"][0]["name"], "Salon")
        self.assertNotIn("access_token", json.dumps(etat))
        self.assertNotIn("refresh_token", json.dumps(etat))

    def test_lancement_de_playlist_ne_accepte_que_les_playlists_du_compte(self):
        with patch("tools.spotify._configure", return_value=True), \
                patch("tools.spotify._mes_playlists", return_value=[
                    {"id": "playlist-1", "name": "Trajet"},
                ]), \
                patch("tools.spotify._demarrer_lecture",
                      return_value=SimpleNamespace(status_code=204)) as demarrer:
            resultat = spotify.commander_hud_spotify(
                "playlist", playlist_id="playlist-inconnu")

        self.assertFalse(resultat["ok"])
        demarrer.assert_not_called()

    def test_demande_generique_lance_une_playlist_favorite(self):
        playlist = {"id": "playlist-1", "name": "Trajet"}
        with patch("tools.spotify._configure", return_value=True), \
                patch("tools.spotify._mes_playlists", return_value=[playlist]), \
                patch("tools.spotify._favoris_hud", return_value=["playlist-1"]), \
                patch("tools.spotify.random.choice", return_value=playlist), \
                patch("tools.spotify._playlist_id", return_value="playlist-1"), \
                patch("tools.spotify._demarrer_lecture",
                      return_value=SimpleNamespace(status_code=204)) as demarrer:
            resultat = spotify.lire_spotify()

        self.assertEqual(resultat, "Je lance « Trajet » sur Spotify.")
        demarrer.assert_called_once_with("spotify:playlist:playlist-1", "playlist",
                                         device_id=None)

    def test_api_403_demande_confirmation_avant_repli_mpv(self):
        response = SimpleNamespace(status_code=403)
        erreur = spotify.requests.HTTPError(
            "403 Forbidden for url: https://api.spotify.com/v1/search",
            response=response,
        )
        with patch("tools.spotify._configure", return_value=True), \
                patch("tools.spotify._chercher_media", side_effect=erreur), \
                patch("core.poste_distant.executer_principal", return_value=None), \
                patch.object(spotify.os, "startfile") as ouvrir:
            resultat = spotify.lire_spotify("Just the Two of Us")

        self.assertEqual(registre.nom_en_attente(), "lire_musique")
        self.assertIn("Premium", registre.annonce_en_attente())
        self.assertIn("mpv.net", registre.annonce_en_attente())
        outil, arguments = registre._EN_ATTENTE
        self.assertEqual(outil.nom, "lire_musique")
        self.assertEqual(arguments, {"recherche": "Just the Two of Us"})
        self.assertIn("confirmation", resultat.lower())
        ouvrir.assert_not_called()

    def test_403_de_lecture_ne_demarre_mpv_qu_apres_accord(self):
        with patch("tools.spotify._configure", return_value=True), \
                patch("tools.spotify._chercher_media", return_value={
                    "uri": "spotify:track:abc", "name": "Titre test"}), \
                patch("tools.spotify._demarrer_lecture",
                      return_value=SimpleNamespace(status_code=403)), \
                patch.object(spotify.os, "startfile") as ouvrir:
            resultat = spotify.lire_spotify("Titre test")

        self.assertEqual(registre.nom_en_attente(), "lire_musique")
        self.assertEqual(registre._EN_ATTENTE[1], {"recherche": "Titre test"})
        self.assertIn("confirmation", resultat.lower())
        ouvrir.assert_not_called()

    def test_preferences_favoris_sont_sauvegardees_localement(self):
        with tempfile.TemporaryDirectory() as dossier:
            fichier = Path(dossier) / "hud.json"
            with patch("tools.spotify._fichier_preferences_hud", return_value=fichier):
                spotify._sauver_favoris_hud(["playlist-1", "playlist-2"])
                resultat = spotify._favoris_hud()

        self.assertEqual(resultat, ["playlist-1", "playlist-2"])


if __name__ == "__main__":
    unittest.main()
