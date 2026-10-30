"""CAO : code genere controle, conteneur isole, boucle de reparation, validation, routes HUD."""
import json
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

import hud
from tools import cad

ROOT = Path(__file__).resolve().parents[1]

PIECE_OK = """# cube perce
cote = 20
result = cq.Workplane("XY").box(cote, cote, cote).faces(">Z").workplane().hole(5)
"""


def reglages(**valeurs):
    return lambda cle, defaut=None: valeurs.get(cle, defaut)


class CodeGenereTest(unittest.TestCase):
    def test_extrait_le_bloc_python_sans_import_cadquery(self):
        texte = ("Voici :\n```python\nimport cadquery as cq\nimport math\n"
                 "result = cq.Workplane().box(1, 1, 1)\n```\nBonne journee")
        code = cad.extraire_code(texte)
        self.assertNotIn("import cadquery", code)
        self.assertIn("import math", code)
        self.assertIn("result = cq.Workplane().box(1, 1, 1)", code)

    def test_texte_brut_accepte(self):
        self.assertEqual(cad.extraire_code("result = 1"), "result = 1\n")

    def test_code_correct_accepte(self):
        cad.verifier_code(PIECE_OK)
        cad.verifier_code("import math\nresult = cq.Workplane().circle(math.pi).extrude(2)\n")

    def test_code_dangereux_refuse(self):
        for code, attendu in (
            ("import os\nresult = 1", "Import interdit"),
            ("from subprocess import run\nresult = 1", "Import interdit"),
            ("open('/etc/passwd')\nresult = 1", "Appel interdit"),
            ("result = ().__class__.__bases__", "Attribut interdit"),
            ("eval('1')\nresult = 1", "Appel interdit"),
            ("x = cq.Workplane().box(1, 1, 1)", "variable `result`"),
            ("result = (", "syntaxe"),
        ):
            with self.subTest(code=code), self.assertRaises(ValueError) as e:
                cad.verifier_code(code)
            self.assertIn(attendu, str(e.exception))


class ConteneurTest(unittest.TestCase):
    def test_conteneur_isole(self):
        commande = cad.commande_docker(Path("C:/tmp/travail"), "apercu", nom="t")
        chaine = " ".join(commande)
        for option in ("--network none", "--read-only", "--cap-drop ALL",
                       "--security-opt no-new-privileges", "--pids-limit", "--memory", "--rm"):
            self.assertIn(option, chaine)
        montages = [commande[i + 1] for i, a in enumerate(commande) if a == "-v"]
        self.assertEqual(len(montages), 2)
        self.assertTrue(montages[0].endswith(":/work"))
        self.assertTrue(montages[1].endswith(":/app/executer.py:ro"))
        self.assertEqual(commande[-2:], ["/app/executer.py", "apercu"])

    def test_formats_finaux(self):
        commande = cad.commande_docker(Path("C:/tmp/t"), "export", ["step", "stl"], nom="t")
        self.assertEqual(commande[-3:], ["export", "step", "stl"])
        with patch.object(cad, "reglage", reglages(**{"cad.formats": ["STEP", "dwg", "stl"]})):
            self.assertEqual(cad._formats(), ["step", "stl"])
        with patch.object(cad, "reglage", reglages(**{"cad.formats": "dwg"})):
            self.assertEqual(cad._formats(), ["step"])


class BoucleReparationTest(unittest.TestCase):
    def setUp(self):
        self.dossier = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dossier, ignore_errors=True)

    def test_l_erreur_est_renvoyee_au_modele_qui_corrige(self):
        historiques = []

        def demander(historique):
            historiques.append(list(historique))
            return "result = cq.Workplane().box(1, 1, 1).fillet(5)\n" if len(historiques) == 1 \
                else PIECE_OK

        executions = iter([(False, "StdFail_NotDone: BRep_API: command not done"), (True, "")])
        with patch.object(cad, "_dossier_sortie", return_value=self.dossier), \
                patch.object(cad, "_demander_code", side_effect=demander), \
                patch.object(cad, "executer_dans_docker", side_effect=lambda *a, **k: next(executions)), \
                patch.object(cad, "reglage", reglages(**{"cad.tentatives": 3})):
            ok, code, _, erreur = cad.boucle_generation("Piece a modeliser : un cube")
        self.assertTrue(ok)
        self.assertEqual(code, PIECE_OK)
        self.assertEqual(len(historiques), 2)
        dernier = historiques[1][-1]["content"]
        self.assertIn("StdFail_NotDone", dernier)
        self.assertIn("script complet corrige", dernier)

    def test_controle_statique_compte_comme_un_echec_sans_lancer_docker(self):
        codes = iter(["import os\nresult = 1\n", PIECE_OK])
        with patch.object(cad, "_dossier_sortie", return_value=self.dossier), \
                patch.object(cad, "_demander_code", side_effect=lambda h: next(codes)), \
                patch.object(cad, "executer_dans_docker", return_value=(True, "")) as docker, \
                patch.object(cad, "reglage", reglages()):
            ok, _, _, _ = cad.boucle_generation("cube")
        self.assertTrue(ok)
        self.assertEqual(docker.call_count, 1)        # le script refuse n'a jamais tourne

    def test_conseil_et_changement_d_approche_si_la_meme_erreur_revient(self):
        historiques = []

        def demander(historique):
            historiques.append(list(historique))
            return PIECE_OK

        erreur = "ValueError: Fillets requires that edges be selected"
        with patch.object(cad, "_dossier_sortie", return_value=self.dossier), \
                patch.object(cad, "_demander_code", side_effect=demander), \
                patch.object(cad, "executer_dans_docker", return_value=(False, erreur)), \
                patch.object(cad, "reglage", reglages(**{"cad.tentatives": 3})):
            cad.boucle_generation("cube")
        deuxieme, troisieme = historiques[1][-1]["content"], historiques[2][-1]["content"]
        self.assertIn("Supprime tous les fillet()", deuxieme)
        self.assertNotIn("change d'approche", deuxieme)
        self.assertIn("change d'approche", troisieme)
        self.assertEqual(cad.conseil("erreur inconnue"), "")

    def test_abandon_apres_le_nombre_d_essais(self):
        with patch.object(cad, "_dossier_sortie", return_value=self.dossier), \
                patch.object(cad, "_demander_code", return_value=PIECE_OK) as modele, \
                patch.object(cad, "executer_dans_docker", return_value=(False, "Erreur X")), \
                patch.object(cad, "reglage", reglages(**{"cad.tentatives": 2})):
            ok, _, _, erreur = cad.boucle_generation("cube")
        self.assertFalse(ok)
        self.assertEqual(modele.call_count, 2)
        self.assertEqual(erreur, "Erreur X")


class ValidationTest(unittest.TestCase):
    def setUp(self):
        self.dossier = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dossier, ignore_errors=True)
        self.etat = dict(cad._ETAT)
        self.script = dict(cad._SCRIPT)
        self.addCleanup(cad._ETAT.update, self.etat)
        self.addCleanup(cad._SCRIPT.update, self.script)

    def test_rien_a_valider(self):
        cad._ETAT.update(statut="vide")
        cad._SCRIPT.update(code="", travail=None)
        ok, message = cad.valider()
        self.assertFalse(ok)
        self.assertIn("Aucun apercu", message)

    def test_export_step_et_script_dans_le_dossier_de_sortie(self):
        travail = self.dossier / ".travail" / "abc"
        travail.mkdir(parents=True)
        cad._ETAT.update(statut="pret", description="Support en L de 50 mm")
        cad._SCRIPT.update(code=PIECE_OK, travail=travail)

        def exporter(dossier, code, mode, formats):
            self.assertEqual((mode, formats), ("export", ["step"]))
            (Path(dossier) / "piece.step").write_text("ISO-10303-21;", encoding="utf-8")
            return True, ""

        with patch.object(cad, "_dossier_sortie", return_value=self.dossier), \
                patch.object(cad, "executer_dans_docker", side_effect=exporter), \
                patch.object(cad, "reglage", reglages()):
            ok, message = cad.valider()
        self.assertTrue(ok, message)
        steps = list(self.dossier.glob("support-en-l-de-50-mm-*.step"))
        self.assertEqual(len(steps), 1)
        self.assertEqual(steps[0].with_suffix(".py").read_text(encoding="utf-8"), PIECE_OK)
        self.assertEqual(cad._ETAT["statut"], "exporte")

    def test_purge_des_dossiers_de_travail_sauf_l_apercu_affiche(self):
        travail = self.dossier / ".travail"
        for nom in ("ancien", "rate", "affiche"):
            (travail / nom).mkdir(parents=True)
        (self.dossier / "piece.step").write_text("x", encoding="utf-8")
        cad._SCRIPT.update(travail=travail / "affiche")
        with patch.object(cad, "_dossier_sortie", return_value=self.dossier):
            cad._purger_travail()
        self.assertEqual([d.name for d in travail.iterdir()], ["affiche"])
        self.assertTrue((self.dossier / "piece.step").is_file())   # exports intacts

    def test_pas_de_generation_concurrente(self):
        bloque = threading.Event()
        fil = threading.Thread(target=bloque.wait, daemon=True)
        fil.start()
        self.addCleanup(bloque.set)
        with patch.dict(cad._TACHE, {"fil": fil}), \
                patch.object(cad, "_indisponible", return_value=None):
            self.assertIn("deja en cours", cad.concevoir_piece("un cube"))


class RoutesHudTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.serveur = hud._Serveur(("127.0.0.1", 0), hud._Poignee)
        threading.Thread(target=cls.serveur.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.serveur.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.serveur.shutdown()
        cls.serveur.server_close()

    def requete(self, chemin, corps=None, entetes=None):
        req = urllib.request.Request(self.base + chemin, data=corps, headers=entetes or {},
                                     method="POST" if corps is not None else "GET")
        try:
            with urllib.request.urlopen(req, timeout=5) as rep:
                return rep.status, rep.headers.get("Content-Type"), rep.read()
        except urllib.error.HTTPError as e:
            return e.code, None, e.read()

    def test_page_et_three_js_servis_localement(self):
        statut, type_, page = self.requete("/cad")
        self.assertEqual(statut, 200)
        self.assertNotIn(b"https://", page)                   # rien depuis internet
        for chemin in hud._THREE:
            statut, type_, corps = self.requete(chemin)
            self.assertEqual(statut, 200, chemin)
            self.assertIn("javascript", type_)
            self.assertIn(chemin.encode(), page)               # la page reference ces fichiers

    def test_etat_json(self):
        statut, _, corps = self.requete("/api/cad/etat")
        self.assertEqual(statut, 200)
        self.assertIn("statut", json.loads(corps))

    def test_aucun_autre_fichier_vendor(self):
        for chemin in ("/web/vendor/three/LICENSE", "/web/vendor/three/../../hud_cad.html"):
            self.assertEqual(self.requete(chemin)[0], 404, chemin)

    def test_validation_protegee_contre_les_pages_tierces(self):
        with patch.object(cad, "valider", return_value=(True, "exporte")) as valider:
            statut, _, _ = self.requete("/api/cad/valider", b"{}",
                                        {"Content-Type": "application/json"})
            self.assertEqual(statut, 403)
            valider.assert_not_called()
            statut, _, corps = self.requete("/api/cad/valider", b"{}", {
                "Content-Type": "application/json", "X-Jarvis-HUD": "1"})
        self.assertEqual(statut, 200)
        self.assertEqual(json.loads(corps), {"ok": True, "message": "exporte"})


@unittest.skipUnless(cad.docker_pret()[0], "Docker ou l'image jarvis-cadquery absent")
class ConteneurReelTest(unittest.TestCase):
    """Integration : le vrai conteneur (2 a 5 s)."""

    def test_apercu_puis_erreur_lisible(self):
        travail = Path(tempfile.mkdtemp(dir=ROOT / "output"))
        self.addCleanup(shutil.rmtree, travail, ignore_errors=True)
        ok, erreur = cad.executer_dans_docker(travail, PIECE_OK, "apercu")
        self.assertTrue(ok, erreur)
        infos = json.loads((travail / "infos.json").read_text(encoding="utf-8"))
        self.assertEqual(infos["dimensions"], [20.0, 20.0, 20.0])
        self.assertTrue((travail / "apercu.stl").stat().st_size > 1000)

        ok, erreur = cad.executer_dans_docker(
            travail, "result = cq.Workplane().box(1, 1, 1).fillet(5)\n", "apercu")
        self.assertFalse(ok)
        self.assertIn("piece.py", erreur)               # l'erreur pointe la ligne du script


if __name__ == "__main__":
    unittest.main()
