"""Visualiseur 3D universel : formats maillés, formats natifs expliques, chemins, routage."""
import json
import shutil
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from core import cad_bibliotheque as cb
from core import maillages
from tools import cad

CUBE_OBJ = """# deux objets
o Cube_A
v 0 0 0
v 10 0 0
v 10 10 0
v 0 10 0
f 1 2 3 4
o Cube_B
v 20 0 0
v 30 0 0
v 30 10 5
f -3 -2 -1
"""


class MaillagesTest(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)

    def test_obj_objets_separes_et_indices_negatifs(self):
        (self.d / "m.obj").write_text(CUBE_OBJ, encoding="utf-8")
        pieces = maillages.lire(self.d / "m.obj")
        self.assertEqual([n for n, _ in pieces], ["Cube_A", "Cube_B"])
        self.assertEqual([len(t) // 9 for _, t in pieces], [2, 1])    # quadrangle -> 2 triangles
        infos = maillages.ecrire_apercu(pieces, self.d / "w")
        self.assertEqual([p["nom"] for p in infos["pieces"]], ["Cube_A", "Cube_B"])
        self.assertEqual(infos["dimensions"], [30.0, 10.0, 5.0])
        self.assertEqual(maillages.lire(self.d / "w" / "apercu_1.stl")[0][1].tolist(),
                         [20.0, 0.0, 0.0, 30.0, 0.0, 0.0, 30.0, 10.0, 5.0])

    def test_ply_texte_et_binaire_et_off(self):
        entete = ("ply\nformat {}\nelement vertex 3\nproperty float x\nproperty float y\n"
                  "property float z\nelement face 1\nproperty list uchar int vertex_indices\nend_header\n")
        (self.d / "a.ply").write_text(entete.format("ascii 1.0") + "0 0 0\n1 0 0\n0 2 3\n3 0 1 2\n",
                                      encoding="ascii")
        (self.d / "b.ply").write_bytes(entete.format("binary_little_endian 1.0").encode()
                                       + struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 2, 3)
                                       + struct.pack("<B3i", 3, 0, 1, 2))
        (self.d / "c.off").write_text("OFF\n3 1 0\n0 0 0\n1 0 0\n0 2 3\n3 0 1 2\n", encoding="ascii")
        for nom in ("a.ply", "b.ply", "c.off"):
            with self.subTest(nom=nom):
                (_, tri), = maillages.lire(self.d / nom)
                self.assertEqual(tri.tolist(), [0, 0, 0, 1, 0, 0, 0, 2, 3])

    def test_piece_unique_decoupee_par_la_page(self):
        (self.d / "p.obj").write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n", encoding="utf-8")
        infos = maillages.ecrire_apercu(maillages.lire(self.d / "p.obj"), self.d / "w")
        self.assertTrue(infos["separer"])
        self.assertEqual(infos["pieces"], [])
        self.assertTrue((self.d / "w" / "apercu.stl").is_file())

    def test_fichier_vide_ou_illisible(self):
        (self.d / "v.obj").write_text("# rien\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            maillages.lire(self.d / "v.obj")


class FormatsTest(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)

    def test_formats_natifs_expliques(self):
        with zipfile.ZipFile(self.d / "engine.zip", "w") as z:
            z.writestr("Engine.SLDASM", "x")
            z.writestr("Components/Piston.SLDPRT", "x")
        (self.d / "piece.ipt").write_bytes(b"x")
        self.assertIn("SolidWorks", cb.explication_format(self.d / "engine.zip"))
        self.assertIn("Exporte-le en STEP", cb.explication_format(self.d / "engine.zip"))
        self.assertIn("Inventor", cb.explication_format(self.d / "piece.ipt"))
        self.assertIn("GLB", cb.explication_format(self.d / "a.glb"))
        self.assertEqual(cb.explication_format(self.d / "a.step"), "")
        with self.assertRaises(ValueError):
            cb.extraire_modele(self.d / "engine.zip", self.d / "w")

    def test_step_avant_les_pieces_stl(self):
        for nom in ("4 Stroke Engine.STEP", "4 Stroke Engine - Piston ring-7.STL",
                    "4 Stroke Engine - Crank Shaft-2.STL", "engine.SLDASM"):
            (self.d / nom).write_bytes(b"x")
        self.assertEqual(cb.trouver_telechargement("moteur", self.d).name, "4 Stroke Engine.STEP")
        self.assertEqual(cb.trouver_telechargement("vilebrequin", self.d).name,
                         "4 Stroke Engine - Crank Shaft-2.STL")

    def test_formats_cao_copies_sous_un_nom_fixe(self):
        for nom, attendu in (("a.STP", "source.step"), ("b.igs", "source.iges"),
                             ("c.brep", "source.brep"), ("d.OBJ", "source.obj")):
            (self.d / nom).write_bytes(b"x")
            with self.subTest(nom=nom):
                self.assertEqual(cb.extraire_modele(self.d / nom, self.d / nom[0])[0].name, attendu)

    def test_chemin_dans_la_phrase(self):
        f = self.d / "mon moteur.step"
        f.write_bytes(b"x")
        self.assertEqual(cb.chemin_dans_texte(f"affiche {f} dans le HUD"), f)
        self.assertEqual(cb.chemin_dans_texte(f'ouvre "{f}"'), f)
        self.assertIsNone(cb.chemin_dans_texte("affiche C:\\nexistepas\\x.step"))


class OutilTest(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.addCleanup(cad._ETAT.update, dict(cad._ETAT))
        cad._ETAT["statut"] = "vide"

    def test_routage_chemin_et_zip(self):
        f = self.d / "boite.obj"
        f.write_text(CUBE_OBJ, encoding="utf-8")
        self.assertEqual(cad.router_conception(f"ouvre {f}"), ("afficher_fichier_3d", {"fichier": str(f)}))
        self.assertEqual(cad.router_conception("ouvre le zip du moteur"),
                         ("afficher_fichier_3d", {"fichier": "moteur"}))
        self.assertEqual(cad.router_conception("affiche le moteur dans le HUD"),
                         ("afficher_fichier_3d", {"fichier": "moteur"}))

    def test_obj_affiche_sans_docker(self):
        f = self.d / "boite.obj"
        f.write_text(CUBE_OBJ, encoding="utf-8")
        with patch.object(cad, "_dossier_sortie", return_value=self.d / "out"), \
                patch.object(cad, "ouvrir_fenetre_apercu"), patch.object(cad, "_parler") as parler, \
                patch.object(cad, "_indisponible", return_value="Docker absent"):
            cad.afficher_fichier_3d(str(f))
            cad._TACHE["fil"].join(10)
        self.assertEqual((cad._ETAT["statut"], cad._ETAT["mode"]), ("pret", "import"))
        self.assertEqual(len(cad._ETAT["infos"]["pieces"]), 2)
        self.assertIn("2 pieces", parler.call_args[0][0])

    def test_format_natif_explique_sans_rien_lancer(self):
        f = self.d / "moteur.SLDASM"
        f.write_bytes(b"x")
        with patch.object(cad, "_importer") as importer:
            self.assertIn("SolidWorks", cad.afficher_fichier_3d(str(f)))
        importer.assert_not_called()

    def test_concevoir_tolere_un_argument_mal_nomme(self):
        with patch.object(cad, "_indisponible", return_value=None), \
                patch.object(cad, "_lancer", return_value=True) as lancer:
            cad.concevoir_piece(piece="une équerre de 40 mm")
        self.assertEqual(lancer.call_args.args[1], "une équerre de 40 mm")


if __name__ == "__main__":
    unittest.main()
