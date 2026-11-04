"""Atelier : code execute uniquement dans un conteneur isole, jamais sur la machine."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from core import atelier, registre

registre.charger_outils()


class CommandeTest(unittest.TestCase):
    def test_conteneur_durci(self):
        cmd = atelier.commande(Path("C:/travail"), "jarvis-atelier-test")
        texte = " ".join(cmd)
        for option in ("--network none", "--read-only", "--cap-drop ALL",
                       "--security-opt no-new-privileges", "--pids-limit", "--memory", "--cpus",
                       "--rm"):
            self.assertIn(option, texte)
        montages = [cmd[i + 1] for i, a in enumerate(cmd) if a == "-v"]
        self.assertEqual(len(montages), 1)                      # seul le dossier jetable
        self.assertTrue(montages[0].endswith(":/work"))
        self.assertNotIn("--privileged", cmd)


class ExecutionTest(unittest.TestCase):
    def setUp(self):
        self._dossier = tempfile.TemporaryDirectory()
        self.dossier = Path(self._dossier.name)

    def tearDown(self):
        self._dossier.cleanup()

    def test_sans_docker_rien_ne_s_execute_sur_la_machine(self):
        with mock.patch("shutil.which", return_value=None), \
                mock.patch("subprocess.run") as run, mock.patch("subprocess.Popen") as popen:
            r = atelier.executer("print(1)", self.dossier)
        self.assertFalse(r.ok)
        self.assertIn("Docker", r.erreur)
        run.assert_not_called()
        popen.assert_not_called()

    def test_docker_arrete(self):
        refus = SimpleNamespace(returncode=1, stderr=b"error during connect: open //./pipe/docker")
        with mock.patch("shutil.which", return_value="docker"), \
                mock.patch("subprocess.run", return_value=refus) as run:
            self.assertEqual(atelier.pret(), (False, "Docker Desktop n'a pas demarre."))
        self.assertIn(["docker", "desktop", "start"], [appel.args[0] for appel in run.call_args_list])

    def test_docker_ferme_est_demarre(self):
        refus = SimpleNamespace(returncode=1, stderr=b"error during connect: open //./pipe/docker")
        ok = SimpleNamespace(returncode=0, stderr=b"")
        with mock.patch("shutil.which", return_value="docker"), \
                mock.patch("subprocess.run", side_effect=[refus, ok, ok]):
            self.assertEqual(atelier.pret(), (True, ""))

    def test_atelier_visible_quand_aucun_outil_ne_convient(self):
        from core.routage_intentions import modules_pour_phrase
        self.assertIn("atelier", modules_pour_phrase("Quel jour tombera le 25 decembre 2030 ?"))

    def _executer(self, code, retour):
        appels = []

        def run(cmd, **k):
            appels.append(cmd)
            if cmd[:3] == ["docker", "image", "inspect"]:
                return SimpleNamespace(returncode=0, stderr=b"")
            travail = Path(cmd[cmd.index("-v") + 1].rsplit(":/work", 1)[0])
            (travail / "courbe.png").write_bytes(b"png")
            return retour

        with mock.patch("shutil.which", return_value="docker"), \
                mock.patch("subprocess.run", side_effect=run):
            return atelier.executer(code, self.dossier), appels

    def test_succes_sortie_et_fichiers(self):
        r, appels = self._executer("print(42)", SimpleNamespace(returncode=0, stdout="42\n", stderr=""))
        self.assertTrue(r.ok)
        self.assertEqual(r.sortie, "42")
        self.assertEqual([f.name for f in r.fichiers], ["courbe.png"])
        self.assertEqual((r.dossier / "main.py").read_text(encoding="utf-8"), "print(42)")
        self.assertEqual(appels[-1][-3:], ["python", "-u", "main.py"])

    def test_erreur_rendue_pour_corriger(self):
        retour = SimpleNamespace(returncode=1, stdout="", stderr="Traceback\nNameError: x")
        r, _ = self._executer("print(x)", retour)
        self.assertFalse(r.ok)
        self.assertIn("NameError", r.erreur)

    def test_depassement_memoire_explique(self):
        r, _ = self._executer("x", SimpleNamespace(returncode=137, stdout="", stderr="Killed"))
        self.assertIn("memoire", r.erreur)

    def test_boucle_infinie_arretee(self):
        def run(cmd, **k):
            if cmd[:3] == ["docker", "image", "inspect"]:
                return SimpleNamespace(returncode=0, stderr=b"")
            if cmd[:2] == ["docker", "kill"]:
                return SimpleNamespace(returncode=0)
            raise subprocess.TimeoutExpired(cmd, 60)

        with mock.patch("shutil.which", return_value="docker"), \
                mock.patch("subprocess.run", side_effect=run) as appel:
            r = atelier.executer("while True: pass", self.dossier)
        self.assertFalse(r.ok)
        self.assertIn("arretee", r.erreur)
        self.assertTrue(any(c.args[0][:2] == ["docker", "kill"] for c in appel.call_args_list))

    def test_code_vide_ou_trop_long(self):
        self.assertFalse(atelier.executer("   ", self.dossier).ok)
        self.assertFalse(atelier.executer("x" * (atelier.CODE_MAX + 1), self.dossier).ok)

    def test_sortie_tronquee(self):
        self.assertTrue(atelier._tronquer("a" * 10_000).startswith("[...]"))

    def test_nettoyage_garde_les_derniers(self):
        for i in range(5):
            (self.dossier / f"d{i}").mkdir()
        self.assertEqual(atelier.nettoyer(garder=2, dossier=self.dossier), 3)


class OutilAtelierTest(unittest.TestCase):
    def test_n1_isole_et_jamais_au_mcp(self):
        self.assertEqual(registre.niveau("atelier_python"), "N1")
        self.assertNotIn("atelier_python", {o.nom for o in registre.exposes_mcp()})
        self.assertEqual(registre.niveau("executer_script_python"), "N2")   # sur le PC : confirme

    def test_message_si_docker_absent(self):
        with mock.patch.object(atelier, "executer",
                               return_value=atelier.Resultat(False, erreur="Docker Desktop n'est pas demarre.")):
            texte = registre.get("atelier_python").fonction(code="print(1)")
        self.assertEqual(texte, "Atelier indisponible : Docker Desktop n'est pas demarre.")


if __name__ == "__main__":
    unittest.main()
