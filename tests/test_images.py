"""Generation d'images NVIDIA (FLUX.1-dev) : cle .env, expiration, erreurs honnetes, routage.
Aucun appel reseau : requests est simule."""
import base64
import shutil
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from core import env_local
from core import images_nvidia as im
from tools import images

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64


class Reponse:
    def __init__(self, code=200, corps=None, texte=""):
        self.status_code, self._corps, self.text = code, corps, texte or str(corps)

    def json(self):
        if self._corps is None:
            raise ValueError("pas de json")
        return self._corps


class FauxRequests:
    """Remplace le module requests : renvoie une reponse ou leve une exception."""
    class exceptions:
        class RequestException(Exception):
            pass

        class Timeout(RequestException):
            pass

        class ConnectionError(RequestException):
            pass

    def __init__(self, resultat):
        self.resultat, self.appels = resultat, []

    def post(self, url, json, timeout, headers):
        self.appels.append((url, json, headers))
        if isinstance(self.resultat, Exception):
            raise self.resultat
        return self.resultat


class Base(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.env = self.d / ".env"
        self.ecrire_env(f"FLUX1_API_KEY=nvapi-secret-123\nFLUX1_KEY_EXPIRY={date.today() + timedelta(days=100)}\n")
        p = patch.object(env_local, "FICHIER", self.env)
        p.start()
        self.addCleanup(p.stop)
        reglages = {"images.dossier": str(self.d / "images")}
        # Jamais de vraie fenetre pendant les tests : la vue image est simulee.
        p = patch.object(images, "ouvrir_vue", return_value=True)
        p.start()
        self.addCleanup(p.stop)
        p = patch.object(im, "reglage", lambda c, d=None: reglages.get(c, d))
        p.start()
        self.addCleanup(p.stop)
        for var in ("FLUX1_API_KEY", "FLUX1_KEY_EXPIRY"):
            p = patch.dict("os.environ", {}, clear=False)
            p.start()
            self.addCleanup(p.stop)
            import os
            os.environ.pop(var, None)

    def ecrire_env(self, texte):
        self.env.write_text(texte, encoding="utf-8")

    def generer(self, resultat, **kw):
        faux = FauxRequests(resultat)
        with patch.dict(sys.modules, {"requests": faux}):
            try:
                return im.generer("a humanoid robot", **kw), faux
            except im.ErreurImage as e:
                return e, faux


class EnvTest(Base):
    def test_lecture_du_env(self):
        self.ecrire_env('# commentaire\nexport FLUX1_API_KEY="nvapi-abc"  \nFLUX1_KEY_EXPIRY=2027-04-13 # fin\n')
        self.assertEqual(env_local.valeur("FLUX1_API_KEY"), "nvapi-abc")
        self.assertEqual(env_local.valeur("FLUX1_KEY_EXPIRY"), "2027-04-13")
        self.assertEqual(env_local.valeur("ABSENTE"), "")

    def test_env_ignore_par_git(self):
        import subprocess
        racine = Path(__file__).resolve().parents[1]
        r = subprocess.run(["git", "check-ignore", "-q", ".env"], cwd=racine)
        self.assertEqual(r.returncode, 0, ".env doit etre dans .gitignore")


class ExpirationTest(Base):
    def test_niveaux(self):
        auj = date(2026, 10, 13)
        cas = {"2027-04-13": "ok", "2026-10-20": "alerte", "2026-10-13": "alerte",
               "2026-10-01": "expiree"}
        for fin, niveau in cas.items():
            with self.subTest(fin=fin):
                self.ecrire_env(f"FLUX1_API_KEY=x\nFLUX1_KEY_EXPIRY={fin}\n")
                self.assertEqual(im.etat_cle(auj)[0], niveau)
        self.ecrire_env("FLUX1_API_KEY=x\nFLUX1_KEY_EXPIRY=2026-10-20\n")
        self.assertIn("Ta cle NVIDIA expire dans 7 jours", im.etat_cle(auj)[1])
        self.ecrire_env("FLUX1_API_KEY=x\nFLUX1_KEY_EXPIRY=2026-10-01\n")
        self.assertIn("a expire le 01/10/2026", im.etat_cle(auj)[1])
        self.ecrire_env("FLUX1_KEY_EXPIRY=2027-01-01\n")
        self.assertEqual(im.etat_cle(auj)[0], "absente")
        self.ecrire_env("FLUX1_API_KEY=x\nFLUX1_KEY_EXPIRY=13/04/2027\n")
        self.assertEqual(im.etat_cle(auj)[0], "inconnue")


class GenerationTest(Base):
    def test_succes_fichier_verifie(self):
        corps = {"artifacts": [{"base64": base64.b64encode(JPEG).decode(), "finishReason": "SUCCESS"}]}
        chemin, faux = self.generer(Reponse(200, corps), nom="un robot humanoide")
        self.assertTrue(chemin.is_file())
        self.assertEqual(chemin.read_bytes(), JPEG)
        self.assertTrue(chemin.name.startswith("un-robot-humanoide-") and chemin.suffix == ".jpg")
        url, envoye, entetes = faux.appels[0]
        self.assertEqual(url, "https://ai.api.nvidia.com/v1/genai/black-forest-labs/flux.1-dev")
        self.assertEqual((envoye["prompt"], envoye["mode"], envoye["width"]), ("a humanoid robot", "base", 1024))
        self.assertEqual(entetes["Authorization"], "Bearer nvapi-secret-123")

    def test_erreurs_reelles_jamais_de_faux_succes(self):
        cas = [
            (Reponse(401, {"detail": "Unauthorized"}), "invalide ou expiree"),
            (Reponse(402, {"detail": "no credits"}), "credits"),
            (Reponse(429, {"detail": "rate"}), "quota"),
            (Reponse(404, None, "404 page not found"), "n'existe pas sur l'API hebergee"),
            (Reponse(422, {"detail": "bad width"}), "bad width"),
            (Reponse(503, None, "down"), "serveurs d'images de NVIDIA"),
            (FauxRequests.exceptions.Timeout(), "ne repondent pas"),
            (FauxRequests.exceptions.ConnectionError(), "Pas de connexion"),
            (Reponse(200, {"artifacts": [{"base64": "", "finishReason": "CONTENT_FILTERED"}]}), "filtre"),
            (Reponse(200, {"artifacts": [{"base64": base64.b64encode(b"pas une image").decode(),
                                          "finishReason": "SUCCESS"}]}), "pas une image"),
            (Reponse(200, {"artifacts": []}), "Reponse inattendue"),
        ]
        for resultat, attendu in cas:
            with self.subTest(attendu=attendu):
                erreur, _ = self.generer(resultat)
                self.assertIsInstance(erreur, im.ErreurImage)
                self.assertIn(attendu, str(erreur))
                self.assertNotIn("nvapi-secret-123", str(erreur))           # jamais la cle
        self.assertFalse((self.d / "images").exists() and any((self.d / "images").iterdir()))

    def test_erreur_serveur_nouvel_essai(self):
        class Sequence(FauxRequests):
            def __init__(self, reponses):
                super().__init__(None)
                self.reponses = list(reponses)

            def post(self, url, json, timeout, headers):
                self.appels.append(url)
                return self.reponses.pop(0)
        corps = {"artifacts": [{"base64": base64.b64encode(JPEG).decode(), "finishReason": "SUCCESS"}]}
        faux = Sequence([Reponse(500, None, "Internal Server Error"), Reponse(200, corps)])
        annonces = []
        with patch.dict(sys.modules, {"requests": faux}):
            chemin = im.generer("a flyer", au_nouvel_essai=annonces.append)
        self.assertTrue(chemin.is_file())
        self.assertEqual((len(faux.appels), annonces), (2, [500]))
        self.assertTrue(faux.appels[1].endswith(im.MODELE_SECOURS))     # 2e essai : modele de secours
        faux = Sequence([Reponse(500, None, "x"), Reponse(503, None, "y")])
        with patch.dict(sys.modules, {"requests": faux}), self.assertRaises(im.ErreurImage) as e:
            im.generer("a flyer")
        self.assertIn("modele de secours compris", str(e.exception))
        self.assertIn("pas ta cle", str(e.exception))
        faux = Sequence([Reponse(402, {"detail": "x"})])
        with patch.dict(sys.modules, {"requests": faux}), self.assertRaises(im.ErreurImage):
            im.generer("a flyer")
        self.assertEqual(len(faux.appels), 1)                       # pas de nouvel essai sur 402

    def test_cle_absente_aucun_appel(self):
        self.ecrire_env("FLUX1_KEY_EXPIRY=2027-01-01\n")
        erreur, faux = self.generer(Reponse(200, {}))
        self.assertIn("FLUX1_API_KEY est absente", str(erreur))
        self.assertEqual(faux.appels, [])

    def test_cle_expiree_signalee_dans_l_erreur_401(self):
        self.ecrire_env(f"FLUX1_API_KEY=k\nFLUX1_KEY_EXPIRY={date.today() - timedelta(days=3)}\n")
        erreur, _ = self.generer(Reponse(401, {"detail": "Unauthorized"}))
        self.assertIn("a expire le", str(erreur))


class OutilTest(Base):
    def test_affichee_seulement_apres_creation(self):
        corps = {"artifacts": [{"base64": base64.b64encode(JPEG).decode(), "finishReason": "SUCCESS"}]}
        with patch.dict(sys.modules, {"requests": FauxRequests(Reponse(200, corps))}), \
                patch.object(images, "_prompt_anglais", side_effect=lambda d: "a robot"), \
                patch.object(images, "_par_hud", return_value=False), \
                patch("os.startfile") as ouvrir:          # mode images.affichage: visionneuse
            texte = images.generer_image("génère une image d'un robot humanoïde")
        self.assertIn("L'image est generee", texte)
        self.assertTrue(Path(ouvrir.call_args.args[0]).name.startswith("robot-humanoide-"))
        with patch.dict(sys.modules, {"requests": FauxRequests(Reponse(402, {"detail": "x"}))}), \
                patch.object(images, "_prompt_anglais", side_effect=lambda d: d), \
                patch("os.startfile") as ouvrir:
            texte = images.generer_image("un chat")
        self.assertIn("Aucune image n'a ete creee", texte)
        self.assertNotIn("generee", texte)
        ouvrir.assert_not_called()


class VueImageTest(Base):
    def setUp(self):
        super().setUp()
        self.addCleanup(images._ETAT.update, dict(images._ETAT))
        dossier = self.d / "images"
        dossier.mkdir()
        for i, nom in enumerate(("ancien.jpg", "robot-humanoide-1.jpg")):
            (dossier / nom).write_bytes(JPEG)
            import os
            os.utime(dossier / nom, (1000 + i, 1000 + i))
        (dossier / "notes.txt").write_text("x")

    def test_galerie_et_noms_surs(self):
        self.assertEqual(images.galerie(), ["robot-humanoide-1.jpg", "ancien.jpg"])
        self.assertEqual(images.chemin_image("ancien.jpg"), self.d / "images" / "ancien.jpg")
        for nom in ("../.env", "..%2F.env", ".env", "notes.txt", "absente.jpg", "a/b.jpg", "", "C:/x.jpg"):
            with self.subTest(nom=nom):
                self.assertIsNone(images.chemin_image(nom))

    def test_generation_affichee_dans_le_hud(self):
        corps = {"artifacts": [{"base64": base64.b64encode(JPEG).decode(), "finishReason": "SUCCESS"}]}
        etats = []
        with patch.dict(sys.modules, {"requests": FauxRequests(Reponse(200, corps))}),                 patch.object(images, "_prompt_anglais", side_effect=lambda d: (etats.append(images._ETAT["statut"]), "a robot")[1]),                 patch.object(images, "ouvrir_vue", return_value=True) as vue,                 patch("os.startfile") as visionneuse:
            texte = images.generer_image("génère une image d'un robot")
        self.assertEqual(etats, ["generation"])                      # la vue montre la progression
        vue.assert_called_once()
        visionneuse.assert_not_called()
        self.assertIn("affichee dans le HUD", texte)
        etat = images.etat_public()
        self.assertEqual(etat["statut"], "pret")
        self.assertEqual(etat["galerie"][0], etat["fichier"])

    def test_echec_visible_dans_le_hud(self):
        with patch.dict(sys.modules, {"requests": FauxRequests(Reponse(429, {"detail": "x"}))}),                 patch.object(images, "_prompt_anglais", side_effect=lambda d: d),                 patch.object(images, "ouvrir_vue", return_value=True):
            images.generer_image("un chat")
        etat = images.etat_public()
        self.assertEqual(etat["statut"], "erreur")
        self.assertIn("Aucune image n'a ete creee", etat["message"])

    def test_route_hud(self):
        import threading
        import urllib.error
        import urllib.request
        import hud
        serveur = hud._Serveur(("127.0.0.1", 0), hud._Poignee)
        threading.Thread(target=serveur.serve_forever, daemon=True).start()
        self.addCleanup(serveur.server_close)
        self.addCleanup(serveur.shutdown)
        base = f"http://127.0.0.1:{serveur.server_address[1]}"
        with urllib.request.urlopen(base + "/image/fichier/ancien.jpg", timeout=5) as r:
            self.assertEqual((r.headers["Content-Type"], r.read()), ("image/jpeg", JPEG))
        with urllib.request.urlopen(base + "/image", timeout=5) as r:
            self.assertIn("JARVIS · IMAGE", r.read().decode("utf-8"))
        for chemin in ("/image/fichier/..%2F..%2F.env", "/image/fichier/notes.txt"):
            with self.subTest(chemin=chemin), self.assertRaises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(base + chemin, timeout=5)
            self.assertEqual(e.exception.code, 404)


class RoutageTest(unittest.TestCase):
    def test_phrases(self):
        cas = {
            "génère une image d'un robot humanoïde": "carre",
            "Jarvis, crée une illustration d'une ville futuriste en paysage": "paysage",
            "dessine-moi un chat astronaute": "carre",
            "fais-moi une photo de montagne en portrait": "portrait",
        }
        for phrase, format_image in cas.items():
            with self.subTest(phrase=phrase):
                outil, args = images.router_image(phrase)
                self.assertEqual((outil, args["format"]), ("generer_image", format_image))
        for phrase in ("dessine-moi un support en L de 50 mm", "crée-moi un PCB pour ESP32",
                       "génère le rapport", "crée une note", "modélise une vis M8"):
            with self.subTest(phrase=phrase):
                self.assertIsNone(images.router_image(phrase))

    def test_ouvrir_la_vue(self):
        for phrase in ("montre-moi les images générées", "affiche la dernière image", "ouvre la galerie"):
            with self.subTest(phrase=phrase):
                self.assertEqual(images.router_image(phrase), ("afficher_images", {}))

    def test_nom_court(self):
        self.assertEqual(images._nom_court("Génère une image d'un robot humanoïde"), "robot humanoide")


if __name__ == "__main__":
    unittest.main()
