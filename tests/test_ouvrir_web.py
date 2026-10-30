"""Pages web ouvertes par Jarvis : Brave par defaut, Firefox ou le navigateur systeme si choisis."""
import unittest
from unittest.mock import MagicMock, patch

from core import ouvrir_web

BRAVE = r"C:\b\brave.exe"


def reglages(**valeurs):
    return lambda cle, defaut=None: valeurs.get(cle, defaut)


class OuvrirUrlTest(unittest.TestCase):
    def test_brave_par_defaut(self):
        with patch.object(ouvrir_web, "reglage", reglages()), \
                patch.object(ouvrir_web, "brave_exe", return_value=BRAVE), \
                patch.object(ouvrir_web.subprocess, "Popen") as lancement, \
                patch.object(ouvrir_web.webbrowser, "open_new_tab") as defaut:
            self.assertTrue(ouvrir_web.ouvrir_url("https://www.youtube.com"))
        self.assertEqual(lancement.call_args.args[0], [BRAVE, "https://www.youtube.com"])
        defaut.assert_not_called()
        with patch.object(ouvrir_web, "reglage", reglages()), \
                patch.object(ouvrir_web, "brave_exe", return_value=BRAVE):
            self.assertEqual(ouvrir_web.nom_navigateur(), "Brave")

    def test_sans_brave_le_navigateur_par_defaut(self):
        with patch.object(ouvrir_web, "reglage", reglages()), \
                patch.object(ouvrir_web, "brave_exe", return_value=None), \
                patch.object(ouvrir_web.subprocess, "Popen") as lancement, \
                patch.object(ouvrir_web.webbrowser, "open_new_tab", return_value=True) as defaut:
            self.assertTrue(ouvrir_web.ouvrir_url("https://example.org"))
        lancement.assert_not_called()
        defaut.assert_called_once_with("https://example.org")

    def test_firefox_dans_un_nouvel_onglet_si_choisi(self):
        with patch.object(ouvrir_web, "reglage", reglages(**{"navigateur.prefere": "firefox"})), \
                patch.object(ouvrir_web, "firefox_exe", return_value=r"C:\ff\firefox.exe"), \
                patch.object(ouvrir_web.subprocess, "Popen") as lancement:
            self.assertTrue(ouvrir_web.ouvrir_url("https://www.youtube.com"))
        self.assertEqual(lancement.call_args.args[0],
                         [r"C:\ff\firefox.exe", "-new-tab", "https://www.youtube.com"])

    def test_reglage_systeme_ne_lance_aucun_executable(self):
        with patch.object(ouvrir_web, "reglage", reglages(**{"navigateur.prefere": "systeme"})), \
                patch.object(ouvrir_web, "brave_exe", return_value=BRAVE), \
                patch.object(ouvrir_web, "firefox_exe", return_value=r"C:\ff\firefox.exe"), \
                patch.object(ouvrir_web.subprocess, "Popen") as lancement, \
                patch.object(ouvrir_web.webbrowser, "open_new_tab", return_value=True):
            ouvrir_web.ouvrir_url("https://example.org")
        lancement.assert_not_called()

    def test_brave_exe_respecte_le_reglage(self):
        with patch.object(ouvrir_web, "reglage", reglages(**{"navigateur.brave_exe": BRAVE})), \
                patch.object(ouvrir_web.Path, "is_file", return_value=True):
            self.assertEqual(ouvrir_web.brave_exe(), BRAVE)


class BrowserOpenTest(unittest.TestCase):
    def test_brave_ouvre_dans_le_profil_pilote(self):
        from tools import navigateur
        page = MagicMock()
        page.title.return_value = "Netflix"
        contexte = MagicMock()
        contexte.new_page.return_value = page
        with patch("core.poste_distant.executer_principal", return_value=None), \
                patch.object(ouvrir_web, "reglage", reglages()), \
                patch.object(navigateur, "_connexion", return_value=MagicMock()) as connexion, \
                patch.object(navigateur, "_contexte", return_value=contexte):
            reponse = navigateur.browser_open(url="netflix")
        connexion.assert_called_once()
        page.goto.assert_called_once()
        self.assertEqual(page.goto.call_args.args[0], "https://www.netflix.com")
        self.assertIn("Netflix", reponse)

    def test_ouvre_dans_firefox_sans_lancer_brave(self):
        from tools import navigateur
        with patch("core.poste_distant.executer_principal", return_value=None), \
                patch.object(ouvrir_web, "reglage", reglages(**{"navigateur.prefere": "firefox"})), \
                patch.object(ouvrir_web, "firefox_exe", return_value=r"C:\ff\firefox.exe"), \
                patch.object(ouvrir_web.subprocess, "Popen") as lancement, \
                patch.object(navigateur, "_connexion") as brave:
            reponse = navigateur.browser_open(url="netflix")
        self.assertIn("Firefox", reponse)
        self.assertEqual(lancement.call_args.args[0][-1], "https://www.netflix.com")
        brave.assert_not_called()

    def test_avec_firefox_brave_n_est_jamais_lance_pour_lire(self):
        from tools import navigateur
        with patch.object(ouvrir_web, "reglage", reglages(**{"navigateur.prefere": "firefox"})), \
                patch.object(navigateur, "_BROWSER", None), \
                patch.object(navigateur, "_tenter_cdp", return_value=None), \
                patch.object(navigateur, "_lancer_brave") as lancement:
            self.assertIsNone(navigateur._connexion())
        lancement.assert_not_called()

    def test_profil_brave_dedie_avec_port_de_debug(self):
        from tools import navigateur
        with patch.object(navigateur, "_port_ouvert", return_value=False), \
                patch("core.ouvrir_web.brave_exe", return_value=BRAVE), \
                patch.object(navigateur, "reglage", reglages()), \
                patch.object(navigateur.subprocess, "Popen") as lancement:
            self.assertTrue(navigateur._lancer_brave(9222))
        commande = lancement.call_args.args[0]
        self.assertEqual(commande[0], BRAVE)
        self.assertIn("--remote-debugging-port=9222", commande)
        self.assertTrue(commande[2].endswith("BraveJarvis"))


class FenetresJarvisTest(unittest.TestCase):
    def test_hud_prefere_brave_a_edge(self):
        import hud
        with patch("core.ouvrir_web.brave_exe", return_value=BRAVE), \
                patch.object(hud.os.path, "isfile", return_value=True):
            self.assertEqual(hud._navigateur_application(), BRAVE)

    def test_cockpit_prefere_brave(self):
        from core import cockpit
        with patch.object(cockpit, "reglage", reglages()), \
                patch("core.ouvrir_web.brave_exe", return_value=BRAVE):
            self.assertEqual(cockpit._navigateur(), BRAVE)

    def test_reservation_lance_l_executable_brave(self):
        from tools import reservation
        playwright = MagicMock()
        contexte = playwright.chromium.launch_persistent_context.return_value
        contexte.pages = [MagicMock()]
        with patch.object(reservation, "_CTX", None), \
                patch.object(reservation, "reglage", reglages()), \
                patch("core.playwright_partage.obtenir", return_value=playwright), \
                patch("core.ouvrir_web.brave_exe", return_value=BRAVE):
            reservation._demarrer_navigateur()
            reservation._CTX = None
            reservation._PAGE = None
        options = playwright.chromium.launch_persistent_context.call_args.kwargs
        self.assertEqual(options.get("executable_path"), BRAVE)
        self.assertNotIn("channel", options)


if __name__ == "__main__":
    unittest.main()
