"""Lecteur musical (yt-dlp + mpv.net) : jamais de faux « c'est fait », erreurs reelles."""
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tools import lecteur, media, systeme

MPV = r"C:\mpv\mpvnet.exe"
YTDLP = r"C:\bin\yt-dlp.exe"


def reglages(**valeurs):
    return lambda cle, defaut=None: valeurs.get(cle, defaut)


class DependancesTest(unittest.TestCase):
    def test_tout_est_present(self):
        with patch.object(lecteur, "mpvnet_exe", return_value=MPV), \
                patch.object(lecteur, "ytdlp_exe", return_value=YTDLP):
            self.assertEqual(lecteur.dependances_manquantes(), [])

    def test_absences_signalees_au_demarrage(self):
        with patch.object(lecteur, "mpvnet_exe", return_value=None), \
                patch.object(lecteur, "ytdlp_exe", return_value=None), \
                patch.object(lecteur, "console") as console:
            self.assertFalse(lecteur.verifier_au_demarrage())
        affiche = " ".join(c.args[0] for c in console.call_args_list)
        self.assertIn("mpv.net : MANQUANT", affiche)
        self.assertIn("yt-dlp  : MANQUANT", affiche)

    def test_chemin_configure_prioritaire(self):
        with patch.object(lecteur, "reglage", reglages(**{"lecteur.mpvnet": MPV})), \
                patch.object(lecteur.Path, "is_file", return_value=True):
            self.assertEqual(lecteur.mpvnet_exe(), MPV)

    def test_jarvis_verifie_au_demarrage(self):
        source = (Path(__file__).resolve().parents[1] / "jarvis.py").read_text(encoding="utf-8")
        self.assertIn("lecteur.verifier_au_demarrage()", source)


class LancementTest(unittest.TestCase):
    def test_commande_mpvnet(self):
        with patch.object(lecteur, "mpvnet_exe", return_value=MPV), \
                patch.object(lecteur, "ytdlp_exe", return_value=YTDLP), \
                patch.object(lecteur, "reglage", reglages(**{"lecteur.volume": 60})):
            commande = lecteur.commande_lancement("https://www.youtube.com/watch?v=x")
        self.assertEqual(commande[0], MPV)
        self.assertEqual(commande[-1], "https://www.youtube.com/watch?v=x")
        for option in (f"--input-ipc-server={lecteur.PIPE}", "--process-instance=multi",
                       "--idle=yes", "--video=no", "--volume=60",
                       f"--script-opts=ytdl_hook-ytdl_path={YTDLP}",
                       "--window-minimized=yes"):
            self.assertIn(option, commande)
        self.assertTrue(any(o.startswith("--log-file=") for o in commande))

    def test_fenetre_visible_sur_demande(self):
        with patch.object(lecteur, "mpvnet_exe", return_value=MPV), \
                patch.object(lecteur, "ytdlp_exe", return_value=YTDLP), \
                patch.object(lecteur, "reglage", reglages(**{"lecteur.fenetre": "visible"})):
            self.assertNotIn("--window-minimized=yes", lecteur.commande_lancement("u"))


class LireMusiqueTest(unittest.TestCase):
    def setUp(self):
        for cible, valeur in (("dependances_manquantes", []), ("console", None)):
            p = patch.object(lecteur, cible, return_value=valeur)
            p.start()
            self.addCleanup(p.stop)

    def test_lecture_confirmee_annonce_le_titre(self):
        with patch.object(lecteur, "chercher", return_value=("Daft Punk - Get Lucky", "u", "4:08")), \
                patch.object(lecteur, "jouer", return_value=(True, "")) as jouer:
            self.assertEqual(lecteur.lire_musique("get lucky"), "C'est parti : « Daft Punk - Get Lucky ».")
        jouer.assert_called_once_with(
            "u", "Daft Punk - Get Lucky", video=False, recherche="get lucky")

    def test_echec_du_lecteur_rapporte_l_erreur_reelle(self):
        with patch.object(lecteur, "chercher", return_value=("T", "u", "")), \
                patch.object(lecteur, "jouer", return_value=(False, "Failed to recognize file format.")):
            reponse = lecteur.lire_musique("x")
        self.assertIn("Je n'arrive pas a lancer", reponse)
        self.assertIn("Failed to recognize file format.", reponse)
        self.assertNotIn("C'est parti", reponse)

    def test_echec_de_la_recherche(self):
        with patch.object(lecteur, "chercher", side_effect=RuntimeError("ERROR: Unable to download")), \
                patch.object(lecteur, "jouer") as jouer:
            reponse = lecteur.lire_musique("zzz")
        self.assertIn("ERROR: Unable to download", reponse)
        jouer.assert_not_called()

    def test_dependance_absente_rien_n_est_lance(self):
        with patch.object(lecteur, "dependances_manquantes", return_value=["mpv.net introuvable"]), \
                patch.object(lecteur, "chercher") as chercher:
            reponse = lecteur.lire_musique("x")
        self.assertIn("mpv.net introuvable", reponse)
        chercher.assert_not_called()

    def test_sans_recherche_reprend_la_musique_en_pause(self):
        with patch.object(lecteur, "etat", return_value={"titre": "T", "pause": True, "position": 3}), \
                patch.object(lecteur, "ipc") as ipc, patch.object(lecteur, "chercher") as chercher:
            self.assertEqual(lecteur.lire_musique(""), "Je reprends « T ».")
        ipc.assert_called_once_with(["set_property", "pause", False])
        chercher.assert_not_called()

    def test_sans_recherche_ni_lecteur_joue_la_selection_par_defaut(self):
        with patch.object(lecteur, "etat", return_value=None), \
                patch.object(lecteur, "reglage", reglages(**{"lecteur.recherche_defaut": "jazz"})), \
                patch.object(lecteur, "chercher", return_value=("Jazz", "u", "")) as chercher, \
                patch.object(lecteur, "jouer", return_value=(True, "")) as jouer:
            lecteur.lire_musique("")
        chercher.assert_called_once_with("jazz")
        jouer.assert_called_once_with("u", "Jazz", video=False, recherche="jazz")


class PlaylistsLocalesTest(unittest.TestCase):
    def setUp(self):
        self.dossier = tempfile.TemporaryDirectory()
        self.fichier_patcher = patch.object(
            lecteur, "FICHIER_PLAYLISTS",
            Path(self.dossier.name) / "playlists.json")
        self.fichier_patcher.start()
        lecteur._effacer_playlist_active()

    def tearDown(self):
        lecteur._effacer_playlist_active()
        self.fichier_patcher.stop()
        self.dossier.cleanup()

    def test_deux_playlists_initiales(self):
        playlists = lecteur.playlists_locales()
        self.assertEqual([(p["id"], p["nom"]) for p in playlists],
                         [("favoris", "Favoris"), ("travail", "Travail")])

    def test_cree_une_playlist_puis_refuse_un_nom_deja_utilise(self):
        playlist = lecteur.creer_playlist("  Soirée   calme ")
        self.assertEqual(playlist["nom"], "Soirée calme")
        with self.assertRaisesRegex(ValueError, "déjà ce nom"):
            lecteur.creer_playlist("soirée calme")

    def test_reference_de_piste_ne_sauvegarde_que_titre_et_recherche(self):
        piste = lecteur.ajouter_piste("favoris", "  Daft Punk - Get Lucky  ")
        enregistre = json.loads(lecteur.FICHIER_PLAYLISTS.read_text(encoding="utf-8"))
        sauvegardee = enregistre["playlists"][0]["pistes"][0]
        self.assertEqual(piste["recherche"], "Daft Punk - Get Lucky")
        self.assertEqual(set(sauvegardee), {"id", "titre", "recherche"})
        self.assertNotIn("url", sauvegardee)
        self.assertNotIn("audio", sauvegardee)

    def test_ajout_en_cours_demande_un_lecteur_actif(self):
        with patch.object(lecteur, "etat", return_value=None):
            with self.assertRaisesRegex(ValueError, "Aucun morceau"):
                lecteur.ajouter_morceau_en_cours("favoris")

    def test_suppression_protege_les_listes_integrees_et_supprime_une_liste_custom(self):
        with self.assertRaisesRegex(ValueError, "intégrées"):
            lecteur.supprimer_playlist("favoris")
        playlist = lecteur.creer_playlist("À supprimer")
        lecteur.supprimer_playlist(playlist["id"])
        self.assertNotIn(playlist["id"], {
            element["id"] for element in lecteur.playlists_locales()})

    def test_lancement_de_playlist_commence_a_la_premiere_piste(self):
        premiere = lecteur.ajouter_piste("travail", "Focus musique")
        lecteur.ajouter_piste("travail", "Ambient électronique")
        with patch.object(lecteur, "_executer_recherche",
                          return_value=("C'est parti.", True)) as executer:
            resultat = lecteur.lire_playlist("travail")

        self.assertEqual(resultat, "C'est parti.")
        executer.assert_called_once_with("Focus musique", dans_playlist=True)
        self.assertEqual(lecteur._ETAT["piste_id"], premiere["id"])
        self.assertEqual(lecteur._ETAT["playlist_index"], 0)

    def test_fin_de_piste_enchaine_la_recherche_suivante(self):
        premiere = lecteur.ajouter_piste("favoris", "Première")
        suivante = lecteur.ajouter_piste("favoris", "Suivante")
        lecteur._ETAT.update(
            playlist_id="favoris", playlist_nom="Favoris",
            playlist_pistes=[premiere, suivante], playlist_index=0,
            piste_id=premiere["id"])
        with patch.object(lecteur, "_executer_recherche",
                          return_value=("C'est parti.", True)) as executer:
            self.assertTrue(lecteur._lire_piste_playlist_suivante())

        executer.assert_called_once_with("Suivante", dans_playlist=True)
        self.assertEqual(lecteur._ETAT["piste_id"], suivante["id"])

    def test_fin_de_playlist_efface_la_file_active(self):
        lecteur._ETAT.update(playlist_id="favoris", playlist_pistes=[], playlist_index=0)
        self.assertFalse(lecteur._lire_piste_playlist_suivante())
        self.assertIsNone(lecteur._ETAT["playlist_id"])


class ConfirmationTest(unittest.TestCase):
    def test_hud_ne_consider_pas_le_lecteur_idle_comme_une_lecture(self):
        with patch.object(lecteur, "actif", return_value=True), \
                patch.object(lecteur, "propriete", return_value=True):
            self.assertIsNone(lecteur.etat())

    def test_lecture_reelle_detectee(self):
        valeurs = {"playback-time": 1.5, "path": "u"}
        with patch.object(lecteur, "propriete", side_effect=valeurs.get), \
                patch.object(lecteur.time, "sleep"):
            self.assertEqual(lecteur._attendre_lecture("u", None), (True, ""))

    def test_lecteur_ferme_rapporte_le_journal(self):
        processus = SimpleNamespace(poll=lambda: 1, returncode=1)
        with patch.object(lecteur, "_erreur_journal", return_value="HTTP error 403 Forbidden"), \
                patch.object(lecteur.time, "sleep"):
            ok, detail = lecteur._attendre_lecture("u", processus)
        self.assertFalse(ok)
        self.assertIn("HTTP error 403 Forbidden", detail)

    def test_erreur_lue_dans_le_journal_mpv(self):
        journal = Path(self.id().replace(".", "_") + ".log")
        journal.write_text("[   1.0][v][cplayer] ok\n[   2.9][e][cplayer] Failed to recognize file format.\n",
                           encoding="utf-8")
        self.addCleanup(journal.unlink)
        with patch.object(lecteur, "JOURNAL_MPV", journal):
            self.assertEqual(lecteur._erreur_journal(), "Failed to recognize file format.")


class TransportTest(unittest.TestCase):
    def test_sans_lecteur_rien(self):
        with patch.object(lecteur, "actif", return_value=False):
            self.assertIsNone(lecteur.commande_transport("pause"))

    def test_pause_et_reprise_du_lecteur(self):
        etats = iter([True, False])
        with patch.object(lecteur, "actif", return_value=True), \
                patch.object(lecteur, "ipc") as ipc, \
                patch.object(lecteur, "console"), \
                patch.object(lecteur, "propriete",
                             side_effect=lambda n: "T" if n == "media-title" else next(etats)):
            self.assertEqual(lecteur.commande_transport("pause"), "Musique en pause.")
            self.assertEqual(lecteur.commande_transport("pause"), "Je reprends « T ».")
        ipc.assert_called_with(["cycle", "pause"])

    def test_reprendre_force_la_reprise_du_lecteur(self):
        with patch.object(lecteur, "actif", return_value=True), \
                patch.object(lecteur, "ipc") as ipc, \
                patch.object(lecteur, "propriete",
                             return_value="Titre"):
            resultat = lecteur.commande_transport("reprendre")

        self.assertEqual(resultat, "Je reprends « Titre ».")
        ipc.assert_called_once_with(["set_property", "pause", False])

    def test_suivant_boucle_sur_playlist(self):
        pistes = [{"id": "p1", "titre": "T1", "recherche": "T1"}, {"id": "p2", "titre": "T2", "recherche": "T2"}]
        lecteur._ETAT.update(playlist_id="favoris", playlist_pistes=pistes, playlist_index=1, playlist_nom="Favoris")
        with patch.object(lecteur, "actif", return_value=True), \
             patch.object(lecteur, "_lire_piste_playlist", return_value="C'est parti : T1.") as lire:
            res = lecteur.commande_transport("suivant")
            self.assertEqual(res, "C'est parti : T1.")
            lire.assert_called_once_with("favoris", 0, pistes, "Favoris")

    def test_suivant_retrouve_contexte_playlist_si_morceau_correspondant(self):
        pistes = [{"id": "p1", "titre": "T1", "recherche": "T1"}, {"id": "p2", "titre": "T2", "recherche": "T2"}]
        lecteur._effacer_playlist_active()
        with patch.object(lecteur, "actif", return_value=True), \
             patch.object(lecteur, "propriete", return_value="T1"), \
             patch.object(lecteur, "playlists_locales", return_value=[{"id": "favoris", "nom": "Favoris", "pistes": pistes}]), \
             patch.object(lecteur, "_lire_piste_playlist", return_value="C'est parti : T2.") as lire:
            res = lecteur.commande_transport("suivant")
            self.assertEqual(res, "C'est parti : T2.")
            lire.assert_called_once_with("favoris", 1, pistes, "Favoris")

    def test_controler_media_passe_par_le_lecteur(self):
        with patch("core.poste_distant.executer_principal", return_value=None), \
                patch.object(lecteur, "commande_transport", return_value="Musique en pause."), \
                patch.object(systeme, "_presser") as touche:
            self.assertEqual(systeme.controler_media("pause"), "Musique en pause.")
        touche.assert_not_called()

    def test_touche_windows_sans_faux_c_est_fait(self):
        with patch("core.poste_distant.executer_principal", return_value=None), \
                patch.object(lecteur, "commande_transport", return_value=None), \
                patch.object(systeme, "_presser") as touche:
            reponse = systeme.controler_media("pause")
        touche.assert_called_once()
        self.assertIn("Aucun lecteur de Jarvis n'est ouvert", reponse)
        self.assertNotIn("Fait", reponse)


class ConsoleTest(unittest.TestCase):
    def test_titre_avec_emoji_sur_console_windows(self):
        flux = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
        with patch.object(sys, "stdout", flux):
            lecteur.console("trouve : lofi hip hop radio 📚 beats")
        flux.flush()
        self.assertIn(b"lofi hip hop radio ? beats", flux.buffer.getvalue())


class RoutageTest(unittest.TestCase):
    def test_demandes_musicales_du_pc(self):
        cas = {
            "mets de la musique": ("lire_spotify", {"recherche": ""}),
            "lance la musique": ("lire_spotify", {"recherche": ""}),
            "joue Get Lucky de Daft Punk": ("lire_musique", {"recherche": "get lucky de daft punk"}),
            "mets la chanson Blue Bird": ("lire_musique", {"recherche": "blue bird"}),
            "écoute du jazz sur YouTube": ("lire_musique", {"recherche": "jazz"}),
            "joue Blinding Lights sur Spotify": ("lire_spotify", {
                "recherche": "blinding lights", "type_media": "titre"}),
        }
        for phrase, attendu in cas.items():
            with self.subTest(phrase=phrase):
                self.assertEqual(media.router_commande_media(phrase), attendu)

    def test_demande_vocale_generique_de_musique_est_prioritaire_sur_le_lecteur_local(self):
        from core.routage_intentions import decider_prioritaire
        for phrase in ("mets de la musique", "lance la musique"):
            with self.subTest(phrase=phrase):
                decision = decider_prioritaire(phrase)
                self.assertEqual(decision.outil, "lire_spotify")
                self.assertEqual(decision.arguments, {"recherche": ""})

    def test_phrases_non_musicales_non_detournees(self):
        for phrase in ("mets la lumière du salon en bleu", "lance la série Arcane sur Netflix"):
            with self.subTest(phrase=phrase):
                self.assertNotEqual((media.router_commande_media(phrase) or ("",))[0], "lire_musique")

    def test_lance_un_titre_inconnu_le_joue(self):
        from core.routage_intentions import decider_prioritaire
        cas = {
            "lance l'opening 1 de City Hunter": {"recherche": "opening 1 de city hunter"},
            "Jarvis, est-ce que tu peux lancer Bohemian Rhapsody": {"recherche": "bohemian rhapsody"},
            "mets Bakuman opening 1": {"recherche": "bakuman opening 1"},
            "mets le clip de Thriller": {"recherche": "clip de thriller", "video": True},
        }
        for phrase, arguments in cas.items():
            with self.subTest(phrase=phrase):
                d = decider_prioritaire(phrase)
                self.assertEqual((d.outil, d.arguments), ("lire_musique", arguments))

    def test_lance_une_action_n_est_pas_une_musique(self):
        from core.routage_intentions import decider_prioritaire
        for phrase in ("lance un minuteur de 5 minutes", "démarre l'enregistrement",
                       "lance la calibration des gestes"):
            with self.subTest(phrase=phrase):
                d = decider_prioritaire(phrase)
                self.assertNotEqual(getattr(d, "outil", None), "lire_musique")
        d = decider_prioritaire("lance Spotify")
        self.assertEqual(d.outil, "lancer_spotify")

    def test_video_lance_mpv_avec_image(self):
        with patch.object(lecteur, "mpvnet_exe", return_value=MPV),                 patch.object(lecteur, "ytdlp_exe", return_value=YTDLP),                 patch.object(lecteur, "reglage", reglages()):
            commande = lecteur.commande_lancement("u", video=True)
        self.assertNotIn("--video=no", commande)
        self.assertNotIn("--window-minimized=yes", commande)

    def test_satellite_garde_spotify(self):
        self.assertEqual(media.router_commande_media("mets de la musique", piece="cuisine"),
                         ("lire_spotify", {"recherche": "", "piece": "cuisine"}))
        self.assertIsNone(media.router_commande_media("joue Get Lucky", piece="cuisine"))


if __name__ == "__main__":
    unittest.main()
