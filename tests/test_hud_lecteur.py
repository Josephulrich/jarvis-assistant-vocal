"""API du HUD pour les playlists locales mpv."""
import io
import json
import unittest
from unittest.mock import patch

import hud
from tools import lecteur


class HudLecteurTest(unittest.TestCase):
    def test_api_get_renvoie_letat_du_lecteur(self):
        reponses = []
        requete = type("Requete", (), {})()
        requete.path = "/api/lecteur"
        requete._locale = lambda: True
        requete._json = lambda donnees, statut=200: reponses.append((donnees, statut))
        attendu = {"ok": True, "lecture": None, "playlists": []}
        with patch.object(hud, "_etat_hud_lecteur", return_value=attendu) as etat:
            hud._Poignee.do_GET(requete)

        etat.assert_called_once_with()
        self.assertEqual(reponses, [(attendu, 200)])

    def test_api_post_achemine_une_commande_locale(self):
        corps = b'{"action":"pause"}'
        reponses = []
        requete = type("Requete", (), {})()
        requete.path = "/api/lecteur"
        requete.headers = {
            "Content-Length": str(len(corps)),
            "Content-Type": "application/json",
            "X-Jarvis-HUD": "1",
        }
        requete.rfile = io.BytesIO(corps)
        requete._locale = lambda: True
        requete._json = lambda donnees, statut=200: reponses.append((donnees, statut))
        with patch.object(hud, "_commander_hud_lecteur",
                          return_value={"ok": True, "message": "En pause."}) as commander:
            hud._Poignee.do_POST(requete)

        commander.assert_called_once_with({"action": "pause"})
        self.assertEqual(reponses, [({"ok": True, "message": "En pause."}, 200)])

    def test_creation_playlist_est_transmise_au_lecteur_local(self):
        playlist = {"id": "a" * 32, "nom": "Sport", "pistes": []}
        with patch("tools.lecteur.creer_playlist", return_value=playlist) as creer:
            resultat = hud._commander_hud_lecteur({
                "action": "creer_playlist", "nom": "Sport",
            })

        self.assertEqual(resultat, {"ok": True, "message": "Playlist « Sport » créée."})
        creer.assert_called_once_with("Sport")

    def test_action_refusee_si_le_corps_contient_des_champs_inconnus(self):
        with patch("tools.lecteur.creer_playlist") as creer:
            resultat = hud._commander_hud_lecteur({
                "action": "creer_playlist", "nom": "Test", "chemin": "C:\\audio",
            })

        self.assertFalse(resultat["ok"])
        creer.assert_not_called()

    def test_identifiant_invalide_est_refuse_avant_action(self):
        with patch("tools.lecteur.ajouter_piste") as ajouter:
            resultat = hud._commander_hud_lecteur({
                "action": "ajouter_piste", "playlist_id": "../config",
                "recherche": "jazz",
            })

        self.assertFalse(resultat["ok"])
        ajouter.assert_not_called()

    def test_ajout_de_titre_transmet_une_recherche_et_non_un_fichier(self):
        piste = {"id": "b" * 32, "titre": "Jazz", "recherche": "jazz"}
        with patch("tools.lecteur.ajouter_piste", return_value=piste) as ajouter:
            resultat = hud._commander_hud_lecteur({
                "action": "ajouter_piste", "playlist_id": "favoris",
                "recherche": "jazz",
            })

        self.assertTrue(resultat["ok"])
        ajouter.assert_called_once_with("favoris", "jazz")

    def test_action_reprendre_est_acceptee_par_l_api(self):
        with patch("tools.lecteur.commande_transport",
                   return_value="Je reprends « Titre ».") as commander:
            resultat = hud._commander_hud_lecteur({"action": "reprendre"})

        self.assertTrue(resultat["ok"])
        commander.assert_called_once_with("reprendre")

    def test_etat_public_ne_renvoie_ni_url_ni_chemin_du_media(self):
        lecteur._effacer_playlist_active()
        lecteur._ETAT.update(
            titre="Titre", url="https://youtube.invalid/watch?v=secret",
            recherche="Titre", playlist_id="favoris", playlist_nom="Favoris")
        with patch("tools.lecteur.etat", return_value={
            "titre": "Titre", "pause": False, "position": 12,
        }), patch("tools.lecteur.playlists_locales", return_value=[
            {"id": "favoris", "nom": "Favoris", "pistes": []},
        ]):
            resultat = hud._etat_hud_lecteur()

        texte = json.dumps(resultat)
        self.assertIn("Titre", texte)
        self.assertNotIn("youtube.invalid", texte)
        self.assertNotIn("secret", texte)
        lecteur._effacer_playlist_active()

    def test_exception_de_stockage_est_visible_comme_erreur(self):
        with patch("tools.lecteur.creer_playlist",
                   side_effect=RuntimeError("stockage indisponible")):
            with self.assertRaisesRegex(RuntimeError, "stockage indisponible"):
                hud._commander_hud_lecteur({
                    "action": "creer_playlist", "nom": "Test",
                })


    def test_action_suivant_avec_playlist_id_est_transmise(self):
        with patch("tools.lecteur.commande_transport", return_value="C'est parti : Piste 1.") as commander:
            resultat = hud._commander_hud_lecteur({
                "action": "suivant", "playlist_id": "favoris",
            })
        self.assertTrue(resultat["ok"])
        commander.assert_called_once_with("suivant", playlist_id="favoris")


if __name__ == "__main__":
    unittest.main()
