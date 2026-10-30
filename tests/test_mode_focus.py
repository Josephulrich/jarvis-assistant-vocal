import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import mode_focus
from tools import lecteur


class ModeFocusTest(unittest.TestCase):
    def setUp(self):
        mode_focus._SESSION = None
        self.temporaire = tempfile.TemporaryDirectory()
        self.patch_etat = patch.object(
            mode_focus, "_ETAT", Path(self.temporaire.name) / "focus.json")
        self.patch_etat.start()

    def tearDown(self):
        if mode_focus._SESSION:
            mode_focus.terminer()
        self.patch_etat.stop()
        self.temporaire.cleanup()

    def test_active_et_restaure_les_notifications(self):
        changements = []
        with patch.object(mode_focus, "_notifications_actuelles", return_value=1), \
                patch.object(mode_focus, "_definir_notifications",
                             side_effect=changements.append), \
                patch.object(mode_focus, "_sauver_etat"), \
                patch.object(mode_focus, "_notifier_hud") as hud, \
                patch.object(mode_focus, "_planifier_phase") as planifier, \
                patch.object(lecteur, "etat", return_value=None), \
                patch.object(lecteur, "lire_musique", return_value="C'est parti : Lo-Fi."):
            actif, message = mode_focus.demarrer(45)
            self.assertTrue(actif)
            self.assertIn("45 minutes", message)
            self.assertEqual(changements, [0])
            self.assertEqual(planifier.call_args.args[0], 25 * 60)
            self.assertEqual(planifier.call_args.args[1], "concentration")
            self.assertEqual(mode_focus.terminer(), "Mode concentration terminé. Les notifications ont été restaurées.")

        self.assertEqual(changements, [0, 1])
        self.assertEqual([appel.args[0] for appel in hud.call_args_list], [True, False])

    def test_ne_remplace_pas_une_musique_deja_active(self):
        with patch.object(mode_focus, "_notifications_actuelles", return_value=1), \
                patch.object(mode_focus, "_definir_notifications"), \
                patch.object(mode_focus, "_sauver_etat"), \
                patch.object(mode_focus, "_notifier_hud"), \
                patch.object(mode_focus, "_planifier_phase"), \
                patch.object(lecteur, "etat", return_value={"titre": "Jazz", "pause": False}), \
                patch.object(lecteur, "lire_musique") as jouer, \
                patch.object(lecteur, "arreter_musique") as arreter:
            _, message = mode_focus.demarrer(30)
            self.assertIn("laissée intacte", message)
            jouer.assert_not_called()
            mode_focus.terminer()
            arreter.assert_not_called()

    def test_duree_bornee(self):
        for duree in (0, 241):
            with self.subTest(duree=duree), self.assertRaises(ValueError):
                mode_focus.demarrer(duree)


if __name__ == "__main__":
    unittest.main()
