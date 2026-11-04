"""Une demande de playlist donne une vraie liste, meme sans Spotify et sur un theme vague."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import requests

from core import registre
from tools import lecteur, spotify

TITRES = ["Titre A - Artiste A", "Titre B - Artiste B", "Titre C - Artiste C"]


class Base(unittest.TestCase):
    def setUp(self):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        for cible, attribut, valeur in ((lecteur, "FICHIER_PLAYLISTS", Path(dossier.name) / "p.json"),):
            p = patch.object(cible, attribut, valeur)
            p.start()
            self.addCleanup(p.stop)
        p = patch.object(lecteur, "lire_playlist", return_value="C'est parti")
        self.lire = p.start()
        self.addCleanup(p.stop)

    def pistes(self, nom):
        playlist = next(p for p in lecteur.playlists_locales() if p["nom"] == nom)
        return [t["recherche"] for t in playlist["pistes"]]


class PropositionTests(Base):
    def proposer(self, reponse, theme="chill"):
        with patch("core.ollama_local.discuter", **reponse) as discuter:
            return spotify._proposer_morceaux(theme), discuter

    def test_titres_du_cerveau(self):
        texte = json.dumps({"morceaux": [{"titre": "Gurenge", "artiste": "LiSA"}]})
        self.assertEqual(self.proposer({"return_value": texte})[0], ["Gurenge - LiSA"])

    def test_balises_markdown_autour_du_json(self):
        texte = '```json\n{"morceaux": [{"titre": "Jump", "artiste": "Van Halen"}]}\n```'
        self.assertEqual(self.proposer({"return_value": texte})[0], ["Jump - Van Halen"])

    def test_ollama_indisponible(self):
        self.assertEqual(self.proposer({"side_effect": RuntimeError("Ollama indisponible")})[0], [])

    def test_doublons_retires(self):
        texte = json.dumps({"morceaux": [{"titre": "A", "artiste": "B"}] * 3})
        self.assertEqual(self.proposer({"return_value": texte})[0], ["A - B"])

    def test_panne_ou_reponse_illisible(self):
        self.assertEqual(self.proposer({"side_effect": OSError("panne")})[0], [])
        self.assertEqual(self.proposer({"return_value": "pas du json"})[0], [])
        self.assertEqual(self.proposer({"return_value": '{"morceaux": [{"titre": 1}]}'})[0], [])

    def test_nombre_demande_et_annee_ne_se_confondent_pas(self):
        _, discuter = self.proposer({"return_value": '{"morceaux": []}'}, "30 openings d'anime")
        self.assertIn("Nombre de morceaux : 30", discuter.call_args.args[1])
        _, discuter = self.proposer({"return_value": '{"morceaux": []}'}, "rock des annees 80")
        self.assertIn("Nombre de morceaux : 15", discuter.call_args.args[1])


class CreationTests(Base):
    def test_le_vrai_outil_est_enregistre(self):
        registre.charger_outils()
        outil = registre.get("creer_playlist")
        self.assertIs(outil.fonction, spotify.creer_playlist)
        self.assertEqual(outil.parametres["required"], ["nom"])
        self.assertTrue(outil.final)

    def test_un_theme_devient_une_liste_et_se_lance(self):
        with patch.object(spotify, "_configure", return_value=False), \
                patch.object(spotify, "_proposer_morceaux", return_value=TITRES) as proposer:
            phrase = spotify.creer_playlist("Concentration", theme="pour travailler")
        proposer.assert_called_once_with("pour travailler")
        self.assertEqual(self.pistes("Concentration"), TITRES)
        self.lire.assert_called_once()
        self.assertIn("3 titres", phrase)
        self.assertIn("C'est parti", phrase)

    def test_titres_cites_gardes_tels_quels(self):
        with patch.object(spotify, "_configure", return_value=False), \
                patch.object(spotify, "_proposer_morceaux") as proposer:
            spotify.creer_playlist("Mix", ["Un - A", "Deux - B"])
        proposer.assert_not_called()
        self.assertEqual(self.pistes("Mix"), ["Un - A", "Deux - B"])

    def test_meme_theme_redemande(self):
        with patch.object(spotify, "_configure", return_value=False), \
                patch.object(spotify, "_proposer_morceaux", return_value=TITRES):
            spotify.creer_playlist("Chill", theme="chill")
            phrase = spotify.creer_playlist("Chill", theme="chill")
        self.assertIn("Chill 2", phrase)

    def test_sans_lecture_demandee(self):
        with patch.object(spotify, "_configure", return_value=False), \
                patch.object(spotify, "_proposer_morceaux", return_value=TITRES):
            spotify.creer_playlist("Plus tard", theme="calme", lancer=False)
        self.lire.assert_not_called()

    def test_lecture_impossible_dite_franchement(self):
        self.lire.side_effect = RuntimeError("mpv absent")
        with patch.object(spotify, "_configure", return_value=False), \
                patch.object(spotify, "_proposer_morceaux", return_value=TITRES):
            phrase = spotify.creer_playlist("Panne", theme="calme")
        self.assertIn("mpv absent", phrase)
        self.assertNotIn("C'est parti", phrase)

    def test_spotify_sans_premium_bascule_en_local(self):
        for erreur in (ValueError("reponse non JSON"), requests.ConnectionError("coupure")):
            with self.subTest(erreur=erreur), patch.object(spotify, "_configure", return_value=True), \
                    patch.object(spotify, "_proposer_morceaux", return_value=TITRES), \
                    patch.object(spotify, "_me", side_effect=erreur):
                phrase = spotify.creer_playlist(f"Secours {type(erreur).__name__}", theme="calme")
            self.assertIn("playlist locale", phrase)


if __name__ == "__main__":
    unittest.main()
