"""CAO : une piece conforme a la demande, un montage juste, un plan cote lisible."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import cad_assemblage, cad_conformite, cad_plan
from tools import cad


def infos(dimensions, diametres=()):
    return {"dimensions": dimensions, "percages": [{"diametre": d} for d in diametres]}


class ExigencesTests(unittest.TestCase):
    def test_encombrement_et_trous_extraits(self):
        voulu = cad_conformite.exigences("Plaque de 100 x 60 x 8 mm, 4 trous de diametre 6 mm.")
        self.assertEqual(voulu["boite"], [8.0, 60.0, 100.0])
        self.assertEqual(voulu["trous"], [(4, 6.0)])

    def test_formes_de_dictee(self):
        self.assertEqual(cad_conformite.exigences("une plaque 100 par 60 par 8")["boite"], [8.0, 60.0, 100.0])
        self.assertEqual(cad_conformite.exigences("quatre trous de 5,5 mm")["trous"], [(4, 5.5)])
        self.assertEqual(cad_conformite.exigences("6 trous Ø8")["trous"], [(6, 8.0)])
        self.assertEqual(cad_conformite.exigences("4 trous de passage M3")["trous_m"], [(4, 3.0)])

    def test_plusieurs_encombrements_ambigus_non_juges(self):
        self.assertIsNone(cad_conformite.exigences("base 80 x 50 x 25 et couvercle 80 x 50 x 3")["boite"])


class EcartsTests(unittest.TestCase):
    DEMANDE = "Plaque de 100 x 60 x 8 mm, 4 trous de diametre 6 mm."

    def test_piece_conforme(self):
        self.assertEqual(cad_conformite.ecarts(self.DEMANDE, infos([100, 60, 8], [6, 6, 6, 6])), [])

    def test_orientation_libre(self):
        self.assertEqual(cad_conformite.ecarts(self.DEMANDE, infos([8, 100, 60], [6] * 4)), [])

    def test_cote_fausse_detectee(self):
        ecarts = cad_conformite.ecarts(self.DEMANDE, infos([100, 60, 10], [6] * 4))
        self.assertEqual(len(ecarts), 1)
        self.assertIn("100 x 60 x 8", ecarts[0])

    def test_trou_manquant_detecte(self):
        self.assertIn("3 trou(s)", cad_conformite.ecarts(self.DEMANDE, infos([100, 60, 8], [6] * 3))[0])

    def test_rien_de_mesurable_ne_bloque_pas(self):
        self.assertEqual(cad_conformite.ecarts("une jolie equerre", infos([10, 10, 10])), [])
        self.assertFalse(cad_conformite.verifiable("une jolie equerre"))

    def test_filetage_non_mesure_ne_bloque_pas_les_trous(self):
        self.assertEqual(cad_conformite.ecarts("4 trous de 6 mm", {"dimensions": [1, 1, 1], "percages": None}), [])


class BoucleTests(unittest.TestCase):
    def test_piece_non_conforme_renvoyee_au_modele(self):
        codes = iter(["result = 1", "result = 2"])
        mesures = iter([[100, 60, 10], [100, 60, 8]])
        demandes = []

        def executer(travail, code, mode="apercu", formats=(), delai=None):
            Path(travail).mkdir(parents=True, exist_ok=True)
            (Path(travail) / "infos.json").write_text(
                '{"dimensions": %s, "percages": []}' % list(next(mesures)), encoding="utf-8")
            return True, ""

        def demander(historique):
            demandes.append(historique[-1]["content"])
            return next(codes)

        with tempfile.TemporaryDirectory() as dossier, \
                patch.object(cad, "_dossier_sortie", return_value=Path(dossier)), \
                patch.object(cad, "_demander_code", side_effect=demander), \
                patch.object(cad, "verifier_code"), \
                patch.object(cad, "executer_dans_docker", side_effect=executer):
            ok, code, _, _ = cad.boucle_generation("Plaque de 100 x 60 x 8 mm")
        self.assertTrue(ok)
        self.assertEqual(code, "result = 2")
        self.assertIn("NON CONFORME", demandes[1])


def boitier(vis_z=None):
    trous = [{"diametre": d, "x": 36, "y": 21} for d in (2.5,)]
    return cad_assemblage.valider({"nom": "Boitier", "pieces": [
        {"nom": "Base", "forme": "boite_creuse", "position": [0, 0, 0], "trous": trous,
         "dimensions": {"longueur": 80, "largeur": 50, "hauteur": 25, "paroi": 2}},
        {"nom": "Couvercle", "forme": "boite", "trous": [{"diametre": 3.4, "x": 36, "y": 21}],
         "dimensions": {"longueur": 80, "largeur": 50, "hauteur": 3},
         "sur": {"piece": "Base", "cote": "dessus"}},
        {"nom": "Vis", "forme": "vis", "tete": "cylindrique",
         "dimensions": {"diametre": 3, "longueur": 10, "pas": 0.5},
         "sur": {"piece": "Couvercle", "cote": "dessus", "decalage": [30, 15, 0]}},
    ]})


class MontageTests(unittest.TestCase):
    def test_boite_creuse_acceptee_avec_epaisseur(self):
        n = cad_assemblage.valider({"pieces": [{"nom": "Bac", "forme": "boitier", "dimensions": {
            "longueur": 40, "largeur": 30, "hauteur": 20, "epaisseur": 2}}]})
        self.assertEqual(n["pieces"][0]["dimensions"]["paroi"], 2)

    def test_paroi_trop_epaisse_refusee(self):
        with self.assertRaises(ValueError):
            cad_assemblage.valider({"pieces": [{"nom": "Bac", "forme": "boite_creuse", "dimensions": {
                "longueur": 10, "largeur": 10, "hauteur": 5, "paroi": 6}}]})

    def test_vis_posee_sur_le_couvercle_est_detectee(self):
        self.assertTrue(any("flotte" in d for d in cad_assemblage.controler(boitier())))

    def test_vis_enfilee_tete_en_appui(self):
        n, ajustements = cad_assemblage.visser(boitier())
        vis = n["pieces"][2]
        self.assertEqual(vis["position"], [36.0, 21.0, 18.0])     # couvercle a 28, vis de 10
        self.assertEqual(len(ajustements), 1)
        self.assertEqual(cad_assemblage.controler(n), [])

    def test_position_de_la_vis_survit_a_la_validation(self):
        n, _ = cad_assemblage.visser(boitier())
        self.assertEqual(cad_assemblage.valider(n)["pieces"][2]["position"], [36.0, 21.0, 18.0])

    def test_vis_sans_trou_signalee(self):
        n = boitier()
        n["pieces"][1]["trous"] = []
        n["pieces"][2]["position"] = [36.0, 21.0, 18.0]
        self.assertTrue(any("sans trou" in d for d in cad_assemblage.controler(n)))

    def test_script_du_boitier_contient_ses_piliers(self):
        code = cad_assemblage.generer_script(cad_assemblage.visser(boitier())[0])
        self.assertIn(".shell(-2.0)", code)
        self.assertIn("pilier", code)


CARRE = [[[0, 0], [10, 0]], [[10, 0], [10, 10]], [[10, 10], [0, 10]], [[0, 10], [0, 0]]]
PLAN = {"vues": {nom: {"visibles": CARRE, "cachees": CARRE[:1]}
                 for nom in ("face", "dessus", "droite", "iso")},
        "dimensions": [10, 10, 10], "omises": [],
        "percages": [{"diametre": 6.0, "axe": "Z", "x": 5.0, "y": 5.0, "z": 0.0}]}


class PlanTests(unittest.TestCase):
    def test_pdf_valide(self):
        with tempfile.TemporaryDirectory() as dossier:
            chemin = Path(dossier) / "plan.pdf"
            cad_plan.ecrire_pdf(PLAN, chemin, "Plaque d'essai")
            octets = chemin.read_bytes()
        self.assertTrue(octets.startswith(b"%PDF-1.4"))
        self.assertTrue(octets.rstrip().endswith(b"%%EOF"))
        debut = int(octets.rsplit(b"startxref\n", 1)[1].split(b"\n")[0])
        self.assertEqual(octets[debut:debut + 4], b"xref")

    def test_contenu_du_plan(self):
        texte = cad_plan.contenu(PLAN, "Plaque (essai)")
        self.assertIn("Plaque \\050essai\\051", texte)    # parentheses echappees
        self.assertIn("ISO 2768-m", texte)
        self.assertIn("1 x \\3306", texte)                # O barre en WinAnsi
        self.assertIn("[6 3] 0 d", texte)                 # lignes cachees en tirets

    def test_echelle_normalisee(self):
        self.assertEqual(cad_plan.echelle_commune(PLAN["vues"]), 5)
        grand = [[[0, 0], [2000, 0]], [[2000, 0], [2000, 2000]]]
        vues = {n: {"visibles": grand} for n in ("face", "dessus", "droite")}
        self.assertLess(cad_plan.echelle_commune(vues), 0.5)

    def test_nomenclature_d_un_assemblage(self):
        pieces = [{"nom": "Vis M3 (1)"}, {"nom": "Vis M3 (2)"}, {"nom": "Base"}]
        texte = cad_plan.contenu(PLAN, "Boitier", pieces)
        self.assertIn("2 x Vis M3", texte)
        self.assertIn("1 x Base", texte)


if __name__ == "__main__":
    unittest.main()
