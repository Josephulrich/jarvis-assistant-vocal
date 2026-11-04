"""Jarvis comprend le besoin derriere la formulation : musique, ecran, playlists locales,
mouvements de la vue CAO, et calcule exactement un pont diviseur."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import calcul, cloud, routage, routage_intentions as r
from tools import cad, lecteur

ROOT = Path(__file__).resolve().parents[1]


def route(phrase):
    d = r.decider_prioritaire(phrase)
    return d and (d.type, d.outil, d.arguments)


class MusiqueTest(unittest.TestCase):
    def test_le_son_de_est_une_musique_pas_une_application(self):
        for phrase, recherche in (("ouvre le son de daft punk", "daft punk"),
                                  ("ouvre moi le son de city hunter", "city hunter"),
                                  ("mets moi le son de naruto", "naruto")):
            with self.subTest(phrase=phrase):
                self.assertEqual(route(phrase), ("outil", "lire_musique", {"recherche": recherche}))
        self.assertEqual(route("ouvre chrome")[1], "launch_app")

    def test_playlist_locale_jamais_spotify_par_erreur(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(lecteur, "FICHIER_PLAYLISTS", Path(d) / "p.json"):
            self.assertEqual(route("joue ma playlist travail"),
                             ("outil", "lire_playlist_locale", {"nom": "travail"}))
            self.assertEqual(route("lis la playlist favoris")[1], "lire_playlist_locale")

    def test_creer_une_playlist_sans_spotify_la_cree_en_local(self):
        from tools import spotify
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(lecteur, "FICHIER_PLAYLISTS", Path(d) / "p.json"), \
                mock.patch.object(lecteur, "lire_playlist"), \
                mock.patch.object(spotify, "_proposer_morceaux", return_value=[]), \
                mock.patch.object(spotify, "_configure", return_value=False):
            phrase = spotify.creer_playlist("Openings", [], "Playlist créée par Jarvis : openings city hunter")
            noms = {p["nom"]: [t["recherche"] for t in p["pistes"]] for p in lecteur.playlists_locales()}
        self.assertIn("playlist locale", phrase)
        self.assertEqual(noms["Openings"], ["openings city hunter"])


class EcranTest(unittest.TestCase):
    def test_questions_sur_l_ecran_capturent_l_ecran(self):
        for phrase in ("Qu'est-ce qu'il y a sur mon écran ?", "qu'est-ce qu'il y a ici", "tu vois quoi"):
            with self.subTest(phrase=phrase):
                self.assertEqual(route(phrase)[0], "vision")
        self.assertIsNone(route("qu'est-ce que tu vois sur la webcam"))   # la camera, pas l'ecran


class ModeTest(unittest.TestCase):
    def test_mode_cloud_sans_cle_devient_local(self):
        with mock.patch.object(routage, "mode_configure", return_value="qualite"), \
                mock.patch.object(cloud, "cle_presente", return_value=False):
            self.assertEqual(routage.mode_actuel(), "local")
        with mock.patch.object(routage, "mode_configure", return_value="qualite"), \
                mock.patch.object(cloud, "cle_presente", return_value=True):
            self.assertEqual(routage.mode_actuel(), "qualite")


class PontDiviseurTest(unittest.TestCase):
    def test_valeurs_exactes_12v_vers_5v_et_3v3(self):
        vin, sorties = calcul.pont_dans_phrase(
            "dessine un pont diviseur de tension avec 12V en entrée, 2 sorties à 3.3 et 5v")
        self.assertEqual((vin, sorties), (12.0, [5.0, 3.3]))
        res = calcul.pont_diviseur(vin, sorties)
        self.assertEqual(len(res["resistances"]), 3)
        for voulue, obtenue in res["tensions"]:
            self.assertLess(abs(obtenue - voulue) / voulue, 0.02)
        for _nom, ohms, _de, _vers in res["resistances"]:
            self.assertIn(round(ohms / 10 ** int(f"{ohms:e}".split("e")[1]), 1), calcul.SERIES["E24"])

    def test_refuse_une_sortie_au_dessus_de_l_entree(self):
        with self.assertRaises(calcul.ErreurCalcul):
            calcul.pont_diviseur(5, [12])

    def test_le_schema_recoit_les_valeurs_calculees(self):
        from tools import schema_electronique as se
        with mock.patch.object(se, "_occupe", return_value=False), \
                mock.patch.object(se, "_produire", return_value="Le schema est pret : 3 resistances.") as produire:
            phrase = se.dessiner_schema("pont diviseur 12 V vers 5 V et 3,3 V")
        self.assertIn("CALCULEES EXACTEMENT", produire.call_args[0][0])
        self.assertIn("Valeurs calculees", phrase)


class VueCaoTest(unittest.TestCase):
    def test_mouvements_a_la_voix(self):
        with mock.patch.dict(cad._ETAT, {"statut": "pret"}):
            for phrase, action in (("tourne la pièce à gauche", "tourner_gauche"),
                                   ("montre-moi le dessus", "vue_dessus"),
                                   ("dézoome", "zoom_arriere")):
                with self.subTest(phrase=phrase):
                    self.assertEqual(cad.router_conception(phrase), ("manipuler_vue_cao", {"action": action}))
            version = cad._ETAT["commande"]["version"]
            cad.manipuler_vue_cao("tourner_droite")
            self.assertEqual(cad._ETAT["commande"], {"action": "tourner_droite", "version": version + 1})

    def test_gestes_relayes_a_la_vue_3d(self):
        page = (ROOT / "web" / "hud_stark.html").read_text(encoding="utf-8")
        vue = (ROOT / "web" / "hud_cad.html").read_text(encoding="utf-8")
        self.assertIn('action: "orbite"', page)
        self.assertIn('action: "eclater"', page)
        self.assertIn("cliquerDansCadre", page)
        self.assertIn('e.data.type === "cad-geste"', vue)
        self.assertIn("e.origin === location.origin", vue)          # seulement le HUD lui-meme


if __name__ == "__main__":
    unittest.main()


class RepriseTest(unittest.TestCase):
    def setUp(self):
        from core import tache
        self.tache = tache
        tache.oublier()

    def tearDown(self):
        self.tache.oublier()

    def test_recommence_relance_la_derniere_tache_jamais_la_touche_lecture(self):
        self.tache.memoriser("dessiner_schema", {"description": "un NE555 astable"},
                             "Je n'ai pas reussi a dessiner ce schema apres plusieurs essais.")
        self.tache.memoriser("controler_media", {"action": "pause"}, "Pause.")     # ignore
        for phrase in ("recommence", "recommence le schéma", "réessaie stp", "reprends"):
            with self.subTest(phrase=phrase):
                self.assertEqual(route(phrase), ("outil", "dessiner_schema", {"description": "un NE555 astable"}))
        self.assertIsNone(route("refais-le en 12 V"))           # au modele, avec la tache en contexte
        self.assertIn("a ECHOUE", self.tache.contexte())

    def test_sans_tache_ni_musique_recommence_va_au_modele(self):
        with mock.patch("core.routage_intentions._lecture_en_cours", return_value=False):
            self.assertIsNone(route("recommence"))


class SuiteEtInterjectionTest(unittest.TestCase):
    """Cas reels du 31/10 : « Meme de Tokyo Gevengers » puis « Non, mets-moi l'opening
    numero un de Tokyo Avengers » finissaient en « je n'ai pas d'outil pour faire ca »."""

    def setUp(self):
        from core import tache
        self.tache = tache
        tache.oublier()
        tache.memoriser("lire_musique", {"recherche": "opening 1 de naruto"}, "C'est parti : Naruto.")

    def tearDown(self):
        self.tache.oublier()

    def test_meme_de_reprend_la_derniere_musique_avec_le_nouvel_objet(self):
        self.assertEqual(route("Même de Tokyo Gevengers"),
                         ("outil", "lire_musique", {"recherche": "opening 1 de tokyo gevengers"}))
        self.assertEqual(route("pareil pour One Piece")[2], {"recherche": "opening 1 de one piece"})

    def test_une_interjection_ne_cache_plus_la_demande(self):
        self.assertEqual(route("Non, mets-moi l'opening numéro un de Tokyo Avengers")[1], "lire_musique")
        self.assertEqual(route("Bon, joue du jazz")[1], "lire_musique")

    def test_plus_jamais_la_phrase_d_impasse(self):
        from core import honnetete
        self.assertNotIn("pas d'outil", honnetete.AUCUNE_ACTION)


class ContexteOllamaTest(unittest.TestCase):
    def test_fenetre_assez_grande_pour_la_consigne_et_les_outils(self):
        from core import llm
        self.assertGreaterEqual(llm.contexte_ollama(), 16384)     # 2 048 tronquait la consigne
        source = (ROOT / "core" / "llm.py").read_text(encoding="utf-8")
        self.assertEqual(source.count('"options": {"temperature": 0.3}}'), 0)   # aucun appel sans fenetre
