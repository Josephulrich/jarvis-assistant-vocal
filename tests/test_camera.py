"""Webcam : photo a la demande, jamais enregistree, jamais a distance."""
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np

from core import camera, registre

registre.charger_outils()


class FausseCapture:
    def __init__(self, ouverte=True, images=8):
        self.ouverte, self.restantes, self.liberee = ouverte, images, False

    def isOpened(self):
        return self.ouverte

    def read(self):
        if self.restantes <= 0:
            return False, None
        self.restantes -= 1
        return True, np.zeros((720, 1920, 3), dtype=np.uint8)

    def release(self):
        self.liberee = True


def faux_cv2(capture):
    # Autonome : un autre test remplace cv2 dans sys.modules par un module vide.
    def resize(image, taille):
        largeur, hauteur = taille
        return np.zeros((hauteur, largeur, 3), dtype=np.uint8)

    return SimpleNamespace(VideoCapture=lambda *a: capture, CAP_DSHOW=700, CAP_ANY=0,
                           resize=resize, IMWRITE_JPEG_QUALITY=1,
                           imencode=lambda ext, image, options: (True, np.frombuffer(b"jpeg", np.uint8)))


class PhotoTest(unittest.TestCase):
    def test_photo_redimensionnee_et_webcam_liberee(self):
        capture = FausseCapture()
        with mock.patch.dict(sys.modules, {"cv2": faux_cv2(capture)}):
            image, taille = camera.photographier(0)
        self.assertEqual(taille, (1280, 480))
        self.assertTrue(image)
        self.assertTrue(capture.liberee)

    def test_webcam_tenue_par_les_gestes(self):
        capture = FausseCapture(ouverte=False)
        with mock.patch.dict(sys.modules, {"cv2": faux_cv2(capture)}), \
                mock.patch.object(camera, "_gestes_actifs", return_value=True):
            with self.assertRaisesRegex(camera.ErreurCamera, "gestes"):
                camera.photographier(0)
        self.assertTrue(capture.liberee)

    def test_webcam_absente(self):
        with mock.patch.dict(sys.modules, {"cv2": faux_cv2(FausseCapture(ouverte=False))}), \
                mock.patch.object(camera, "_gestes_actifs", return_value=False):
            with self.assertRaisesRegex(camera.ErreurCamera, "ouvrir la webcam"):
                camera.photographier(0)

    def test_aucune_image(self):
        with mock.patch.dict(sys.modules, {"cv2": faux_cv2(FausseCapture(images=0))}):
            with self.assertRaisesRegex(camera.ErreurCamera, "aucune image"):
                camera.photographier(0)

    def test_sans_opencv(self):
        with mock.patch.dict(sys.modules, {"cv2": None}):
            with self.assertRaisesRegex(camera.ErreurCamera, "OpenCV"):
                camera.photographier(0)

    def test_rien_n_est_ecrit_sur_disque(self):
        capture = FausseCapture()
        with mock.patch.dict(sys.modules, {"cv2": faux_cv2(capture)}), \
                mock.patch("builtins.open") as ouvrir, mock.patch("pathlib.Path.write_bytes") as ecrire:
            camera.photographier(0)
        ouvrir.assert_not_called()
        ecrire.assert_not_called()


class AnalyseTest(unittest.TestCase):
    def test_mode_local_reste_local(self):
        with mock.patch("core.routage.mode_actuel", return_value="local"), \
                mock.patch("core.llm.analyser_vision", return_value="Un condensateur.") as vision, \
                mock.patch("core.cloud.repondre_vision") as nuage:
            self.assertEqual(camera.analyser("C'est quoi ?", "b64"), "Un condensateur.")
        vision.assert_called_once()
        nuage.assert_not_called()

    def test_mode_hybride_passe_par_le_cloud(self):
        with mock.patch("core.routage.mode_actuel", return_value="hybride"), \
                mock.patch("core.cloud.disponible", return_value=True), \
                mock.patch("core.cloud.repondre_vision", return_value="Une resistance.") as nuage:
            self.assertEqual(camera.analyser("C'est quoi ?", "b64"), "Une resistance.")
        nuage.assert_called_once()


class SecuriteCameraTest(unittest.TestCase):
    def test_outil_n1_jamais_a_distance(self):
        self.assertEqual(registre.niveau("regarder_camera"), "N1")
        self.assertNotIn("regarder_camera", {o.nom for o in registre.exposes_mcp()})
        self.assertIn("regarder_camera", registre.JAMAIS_A_DISTANCE)
        # Apres un contenu externe (page, mail), la camera demande confirmation.
        self.assertTrue(registre.confirmation_requise("regarder_camera", apres_contenu_externe=True))

    def test_refusee_depuis_un_satellite(self):
        from core import satellite
        self.assertIn("devant l'ordinateur",
                      satellite._refus_satellite(SimpleNamespace(actions_critiques=True),
                                                 "regarder_camera"))
        self.assertIn("devant l'ordinateur", satellite._executer_outil("regarder_camera", {}))

    def test_refusee_depuis_l_iphone_meme_si_ouverte_par_config(self):
        from core import pont_iphone
        with mock.patch.object(pont_iphone, "reglage",
                               lambda c, d=None: ["regarder_camera"]
                               if c == "pont_iphone.domotique_distante" else d):
            noms = {s["name"] for s in pont_iphone._outils_distants()}
        self.assertNotIn("regarder_camera", noms)

    def test_routage(self):
        from core.routage_intentions import modules_pour_phrase
        self.assertIn("camera", modules_pour_phrase("C'est quoi ce composant que je tiens ?"))


if __name__ == "__main__":
    unittest.main()
