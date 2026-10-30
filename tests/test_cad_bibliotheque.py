"""CAO : piece simple conçue / objet complexe cherche sur GrabCAD / modele telecharge affiche."""
import json
import os
import shutil
import struct
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from core import cad_assemblage as ca
from core import cad_bibliotheque as cb
from tools import cad

ROOT = Path(__file__).resolve().parents[1]


def stl_binaire(chemin, triangles):
    with open(chemin, "wb") as f:
        f.write(b"\0" * 80 + struct.pack("<I", len(triangles)))
        for t in triangles:
            f.write(struct.pack("<12fH", 0, 0, 0, *[c for p in t for c in p], 0))


class ClassementTest(unittest.TestCase):
    def test_simple_complexe_doute(self):
        cas = {
            "un moteur quatre temps": "complexe",
            "une boîte de vitesses manuelle": "complexe",
            "un bras robotique 6 axes": "complexe",
            "un hélicoptère radiocommandé": "complexe",
            "un train d'engrenages": "complexe",
            "une vis M10 de 40 mm": "simple",
            "un écrou M8": "simple",
            "une équerre de 50 mm": "simple",
            "une plaque percée de 4 trous": "simple",
            "un support de moteur NEMA 17": "simple",      # c'est un support
            "une boîte de 60 par 40 mm": "simple",
            "un engrenage de 20 dents": "simple",
            "un objet de 50 mm par 30 mm": "simple",       # cotes precises
            "un truc pour tenir mon téléphone": "doute",
        }
        for description, attendu in cas.items():
            with self.subTest(description=description):
                self.assertEqual(cb.classer(description), attendu)

    def test_url_et_traduction_de_secours(self):
        self.assertEqual(cb.url_grabcad("four stroke engine"),
                         "https://grabcad.com/library?query=four+stroke+engine")
        with patch("core.llm.llm", side_effect=RuntimeError("hors ligne")):
            self.assertEqual(cb.termes_recherche("conçois-moi un moteur quatre temps"),
                             "four stroke engine")

    def test_traduction_du_modele_verifiee(self):
        class Bloc:
            type = "text"

            def __init__(self, texte):
                self.text = texte

        class Modele:
            def __init__(self, texte):
                self.texte = texte

            def repondre(self, *a):
                return type("R", (), {"content": [Bloc(self.texte)]})()

        with patch("core.llm.llm", return_value=Modele("5 speed manual gearbox")):
            self.assertEqual(cb.termes_recherche("une boîte de vitesses 5 rapports"),
                             "5 speed manual gearbox")
        with patch("core.llm.llm", return_value=Modele("Voici les mots-clés : <script>!")):
            self.assertEqual(cb.termes_recherche("un moteur quatre temps"), "four stroke engine")


class TelechargementsTest(unittest.TestCase):
    def setUp(self):
        self.dl = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dl, ignore_errors=True)

    def _fichier(self, nom, contenu=b"x", age=0):
        chemin = self.dl / nom
        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_bytes(contenu)
        t = time.time() - age
        os.utime(chemin, (t, t))
        return chemin

    def test_choix_par_nom_traduit_puis_par_date(self):
        self._fichier("gearbox-assembly.stl", age=300)
        self._fichier("four-stroke-engine.step", age=200)
        self._fichier("notes.pdf", age=0)
        with zipfile.ZipFile(self.dl / "robot-arm.zip", "w") as z:
            z.writestr("STEP/arm.step", "ISO-10303-21;")
        self._fichier("archive-vide.zip", age=0)                  # zip sans modele : ignore
        self.assertEqual(cb.trouver_telechargement("", self.dl).name, "robot-arm.zip")
        self.assertEqual(cb.trouver_telechargement("moteur", self.dl).name, "four-stroke-engine.step")
        self.assertEqual(cb.trouver_telechargement("boite vitesses", self.dl).name, "gearbox-assembly.stl")
        self.assertEqual(cb.trouver_telechargement("stl", self.dl).name, "gearbox-assembly.stl")
        self.assertIsNone(cb.trouver_telechargement("", self.dl / "absent"))

    def test_zip_extrait_sous_un_nom_fixe(self):
        with zipfile.ZipFile(self.dl / "modele.zip", "w") as z:
            z.writestr("../../evil.step", "ISO-10303-21; gros")
            z.writestr("piece.stl", "solid x")
        travail = self.dl / "travail"
        chemin, nom = cb.extraire_modele(self.dl / "modele.zip", travail)
        self.assertEqual((chemin, nom), (travail / "source.step", "evil.step"))   # STEP d'abord
        self.assertEqual(sorted(p.name for p in travail.iterdir()), ["source.step"])
        self.assertFalse((self.dl.parent / "evil.step").exists())

    def test_dimensions_stl(self):
        stl_binaire(self.dl / "a.stl", [((0, 0, 0), (10, 0, 0), (0, 20, 5))])
        self.assertEqual(cb.dimensions_stl(self.dl / "a.stl"), [10.0, 20.0, 5.0])
        (self.dl / "b.stl").write_text("solid s\nvertex 0 0 0\nvertex 1 2 3\nendsolid", encoding="utf-8")
        self.assertEqual(cb.dimensions_stl(self.dl / "b.stl"), [1.0, 2.0, 3.0])


class RoutageTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(cad._ETAT.update, dict(cad._ETAT))
        self.addCleanup(cad._DOUTE.update, dict(cad._DOUTE))
        cad._ETAT["statut"] = "vide"

    def test_phrases(self):
        cas = {
            "affiche le fichier que j'ai téléchargé": ("afficher_fichier_3d", {"fichier": ""}),
            "Jarvis, montre-moi le moteur que j'ai téléchargé": ("afficher_fichier_3d", {"fichier": "moteur"}),
            "ouvre le STL de la boîte de vitesses": ("afficher_fichier_3d",
                                                     {"fichier": "stl boite vitesses"}),
            "cherche un réducteur sur GrabCAD": ("chercher_modele_3d", {"recherche": "un reducteur"}),
            "trouve-moi un modèle 3D de pompe": ("chercher_modele_3d", {"recherche": "un modele 3d de pompe"}),
        }
        for phrase, attendu in cas.items():
            with self.subTest(phrase=phrase):
                self.assertEqual(cad.router_conception(phrase), attendu)
        self.assertIsNone(cad.router_conception("affiche la météo"))

    def test_doute_puis_reponse(self):
        with patch.object(cad, "_indisponible", return_value=None):
            question = cad.concevoir_piece("un truc pour tenir mon téléphone")
        self.assertEqual(question, cb.QUESTION_DOUTE)
        for reponse, genre in (("un objet complexe", "complexe"), ("c'est une pièce simple", "simple"),
                               ("cherche-le dans la bibliothèque", "complexe")):
            with self.subTest(reponse=reponse):
                self.assertEqual(cad.router_conception(reponse), ("concevoir_piece", {
                    "description": "un truc pour tenir mon téléphone", "type": genre}))
        cad._DOUTE["t"] = time.time() - cad.DELAI_DOUTE - 1        # question trop ancienne
        self.assertIsNone(cad.router_conception("un objet complexe"))

    def test_objet_complexe_jamais_modelise(self):
        ouverts = []
        with patch("core.ouvrir_web.ouvrir_url", side_effect=lambda u: ouverts.append(u) or True), \
                patch("core.cad_bibliotheque.termes_recherche", return_value="four stroke engine"), \
                patch.object(cad, "_lancer") as lancer:
            reponse = cad.concevoir_piece("conçois un moteur quatre temps")
        lancer.assert_not_called()
        self.assertEqual(ouverts, ["https://grabcad.com/library?query=four+stroke+engine"])
        self.assertIn("affiche le fichier telecharge", reponse)

    def test_piece_simple_modelisee(self):
        with patch.object(cad, "_indisponible", return_value=None), \
                patch.object(cad, "_lancer", return_value=True) as lancer, \
                patch("core.ouvrir_web.ouvrir_url") as ouvrir:
            cad.concevoir_piece("une vis M8 de 30 mm")
            cad.concevoir_piece("une équerre de 50 mm avec deux trous")
        ouvrir.assert_not_called()
        self.assertEqual([c.args[2] for c in lancer.call_args_list], ["assemblage", "piece"])

    def test_modele_importe_ni_valide_ni_modifie(self):
        cad._ETAT.update(statut="pret", mode="import", source="engine.zip", attente_validation=0.0)
        self.assertIn("rien a exporter", cad.valider_piece())
        self.assertIn("ne peux pas le modifier", cad.modifier_piece("rallonge"))
        self.assertIsNone(cad.router_conception("oui"))
        self.assertEqual(cad.router_conception("éclate la vue sur l'axe Z"),
                         ("vue_eclatee", {"axe": "z", "niveau": 0.6}))


@unittest.skipUnless(cad.docker_pret()[0], "Docker ou l'image jarvis-cadquery absent")
class ImportConteneurTest(unittest.TestCase):
    def test_step_d_assemblage_pieces_nommees(self):
        n, _ = ca.placer(ca.valider({"nom": "Essai", "pieces": [
            {"nom": "Socle", "forme": "boite", "dimensions": {"longueur": 40, "largeur": 30, "hauteur": 5},
             "position": [0, 0, 0]},
            {"nom": "Axe moteur", "forme": "cylindre", "dimensions": {"diametre": 8, "hauteur": 30},
             "sur": {"piece": "Socle", "cote": "dessus"}}]}))
        travail = Path(tempfile.mkdtemp(dir=ROOT / "output"))
        self.addCleanup(shutil.rmtree, travail, ignore_errors=True)
        self.assertEqual(cad.executer_dans_docker(travail, ca.generer_script(n), "export", ["step"]),
                         (True, ""))
        shutil.move(travail / "piece.step", travail / "source.step")
        self.assertEqual(cad.executer_dans_docker(travail, "", "importer"), (True, ""))
        infos = json.loads((travail / "infos.json").read_text(encoding="utf-8"))
        self.assertEqual([p["nom"] for p in infos["pieces"]], ["Socle", "Axe moteur"])
        self.assertTrue((travail / "apercu_1.stl").is_file())


if __name__ == "__main__":
    unittest.main()
