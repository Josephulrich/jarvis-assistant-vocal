"""Maquettes multi-composants : nomenclature verifiee, placement, script, routage, vue eclatee."""
import json
import shutil
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

import hud
from core import cad_assemblage as ca
from tools import cad

ROOT = Path(__file__).resolve().parents[1]


def piece(nom, forme="boite", position=(0, 0, 0), **dims):
    dims = dims or {"longueur": 10, "largeur": 10, "hauteur": 2}
    return {"nom": nom, "forme": forme, "dimensions": dims, "position": list(position)}


class NomenclatureTest(unittest.TestCase):
    def test_extrait_et_normalise(self):
        texte = ('Voici :\n```json\n{"nom": "Carte", "pieces": [\n'
                 '{"nom": "PCB", "forme": "box", "dimensions": {"length": 60, "width": 40, "height": 1.6},'
                 ' "position": [0, 0, 0], "categorie": "inconnue"},]}\n```')
        n = ca.valider(ca.extraire_json(texte))
        p = n["pieces"][0]
        self.assertEqual(p["forme"], "boite")
        self.assertEqual(p["dimensions"], {"longueur": 60.0, "largeur": 40.0, "hauteur": 1.6})
        self.assertEqual(p["categorie"], "structure")
        self.assertEqual(p["rotation"], [0, 0, 0])

    def test_erreurs_claires_pour_le_modele(self):
        cas = (
            ("pas de json", "Aucun objet JSON"),
            ('{"nom": "x", "pieces": [{"nom": "A", "forme": "pyramide", "dimensions": {}}]}', "forme"),
            ('{"nom": "x", "pieces": [{"nom": "A", "forme": "cylindre", "dimensions": {"diametre": 5}}]}',
             "« hauteur » manquante"),
            ('{"nom": "x", "pieces": [{"nom": "A", "forme": "boite", "dimensions": '
             '{"longueur": -1, "largeur": 2, "hauteur": 2}}]}', "hors limites"),
            ('{"nom": "x", "pieces": []}', "entre 1 et"),
        )
        for texte, attendu in cas:
            with self.subTest(attendu=attendu), self.assertRaises(ValueError) as e:
                ca.valider(texte)
            self.assertIn(attendu, str(e.exception))

    def test_noms_rendus_uniques(self):
        n = ca.valider({"pieces": [piece("Doigt"), piece("Doigt", position=(20, 0, 0))]})
        self.assertEqual([p["nom"] for p in n["pieces"]], ["Doigt", "Doigt 2"])

    def test_l_exemple_de_la_consigne_est_valide(self):
        exemple = ca.SYSTEME_ASSEMBLAGE[ca.SYSTEME_ASSEMBLAGE.index("```json"):]
        self.assertGreaterEqual(len(ca.valider(ca.extraire_json(exemple))["pieces"]), 5)


class PlacementTest(unittest.TestCase):
    def test_composants_empiles_au_meme_point_repartis_sur_la_carte(self):
        n = ca.valider({"pieces": [
            piece("PCB", longueur=80, largeur=50, hauteur=2),
            piece("ESP32", position=(0, 0, 2)),
            piece("USB-C", position=(0, 0, 2), longueur=15, largeur=15, hauteur=4),
            piece("Regulateur", position=(0, 0, 2), longueur=10, largeur=5, hauteur=1.5),
        ]})
        m, ajustements = ca.placer(n)
        rects = [ca._rect(p) for p in m["pieces"][1:]]
        for i in range(len(rects)):
            for j in range(i + 1, len(rects)):
                self.assertFalse(ca._chevauche(rects[i], rects[j]), (i, j))
        carte = ca._rect(m["pieces"][0])
        for r in rects:                                   # restes sur la carte
            self.assertTrue(carte[0] <= r[0] and r[1] <= carte[1] and carte[2] <= r[2] and r[3] <= carte[3])
        self.assertEqual(len(ajustements), 2)
        self.assertIn("chevauchait", ajustements[0])

    def test_un_boitier_englobant_n_est_pas_deplace(self):
        n = ca.valider({"pieces": [
            piece("PCB", longueur=80, largeur=50, hauteur=2),
            piece("Boitier", position=(0, 0, -10), longueur=90, largeur=60, hauteur=20),
        ]})
        m, ajustements = ca.placer(n)
        self.assertEqual(m["pieces"][1]["position"], [0, 0, -10])
        self.assertEqual(ajustements, [])


class ScriptTest(unittest.TestCase):
    def test_script_deterministe_et_securise(self):
        n = ca.valider({"nom": "T", "pieces": [
            piece("Plaque « test »'); import os #", longueur=20, largeur=20, hauteur=2),
            {"nom": "Axe", "forme": "cylindre", "dimensions": {"diametre": 4, "hauteur": 10},
             "position": [0, 0, 2], "rotation": [90, 0, 0]},
        ]})
        code = ca.generer_script(n, ["deplacement"])
        compile(code, "piece.py", "exec")
        self.assertNotIn("\nimport os", code)                 # le nom reste une chaine
        self.assertIn("avertissements = ['deplacement']", code)
        self.assertIn("forme.rotate((0, 0, 0), (1, 0, 0), 90.0)", code)

    def test_mode_assemblage_ou_piece(self):
        for texte, attendu in (("un PCB pour un capteur avec un ESP32", True),
                               ("une prothèse myoélectrique de main", True),
                               ("un support en L de 50 mm", False),
                               ("un support de moteur", False)):
            with self.subTest(texte=texte):
                self.assertEqual(ca.est_assemblage(texte), attendu)


class RoutageTest(unittest.TestCase):
    def setUp(self):
        self.etat = dict(cad._ETAT)
        self.addCleanup(cad._ETAT.update, self.etat)

    def test_creation_directe_sans_baratin(self):
        from core.routage_intentions import decider_prioritaire
        for phrase in ("Jarvis, crée-moi un PCB pour un capteur avec un ESP32",
                       "conçois une prothèse myoélectrique de main",
                       "fais-moi un boîtier pour Arduino Uno",
                       "est-ce que tu peux modéliser un support en L de 50 mm"):
            with self.subTest(phrase=phrase):
                d = decider_prioritaire(phrase)
                self.assertEqual(d.outil, "concevoir_piece")
                self.assertNotIn("Jarvis", d.arguments["description"])

    def test_pas_de_faux_positifs(self):
        from core.routage_intentions import decider_prioritaire
        for phrase in ("crée une note pour demain", "fais une pause", "fais-moi un brief"):
            with self.subTest(phrase=phrase):
                self.assertNotEqual(getattr(decider_prioritaire(phrase), "outil", None), "concevoir_piece")

    def test_vue_eclatee_a_la_voix(self):
        cad._ETAT["statut"] = "pret"
        self.assertEqual(cad.router_conception("éclate la vue sur l'axe Z"),
                         ("vue_eclatee", {"axe": "z", "niveau": 0.6}))
        self.assertEqual(cad.router_conception("rassemble la maquette"),
                         ("vue_eclatee", {"axe": "tout", "niveau": 0.0}))
        avant = cad._ETAT["vue"]["version"]
        cad.vue_eclatee("y", 0.8)
        self.assertEqual(cad._ETAT["vue"]["axe"], "y")
        self.assertEqual(cad._ETAT["vue"]["eclate"], 0.8)
        self.assertEqual(cad._ETAT["vue"]["version"], avant + 1)


class BoucleTest(unittest.TestCase):
    def setUp(self):
        self.dossier = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dossier, ignore_errors=True)

    def test_nomenclature_refusee_puis_corrigee(self):
        historiques = []
        bonne = json.dumps({"nom": "Carte", "pieces": [piece("PCB", longueur=40, largeur=30, hauteur=1.6)]})

        def demander(systeme, historique, assemblage=False):
            historiques.append(list(historique))
            return "pas de json" if len(historiques) == 1 else f"```json\n{bonne}\n```"

        with patch.object(cad, "_dossier_sortie", return_value=self.dossier), \
                patch.object(cad, "_demander_texte", side_effect=demander), \
                patch.object(cad, "executer_dans_docker", return_value=(True, "")), \
                patch.object(cad, "reglage", lambda c, d=None: d):
            ok, code, _, _, nomenclature = cad.boucle_assemblage("Objet a concevoir : carte")
        self.assertTrue(ok)
        self.assertEqual(nomenclature["pieces"][0]["nom"], "PCB")
        self.assertIn("Aucun objet JSON", historiques[1][-1]["content"])
        self.assertIn("assemblage = []", code)


class RouteHudTest(unittest.TestCase):
    def test_stl_par_composant_et_rien_d_autre(self):
        serveur = hud._Serveur(("127.0.0.1", 0), hud._Poignee)
        threading.Thread(target=serveur.serve_forever, daemon=True).start()
        self.addCleanup(serveur.server_close)
        self.addCleanup(serveur.shutdown)
        base = f"http://127.0.0.1:{serveur.server_address[1]}"
        dossier = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, dossier, ignore_errors=True)
        (dossier / "apercu_3.stl").write_bytes(b"solid x")
        with patch.dict(cad._SCRIPT, {"travail": dossier}):
            with urllib.request.urlopen(base + "/cad/apercu/3.stl", timeout=5) as rep:
                self.assertEqual(rep.read(), b"solid x")
            for chemin in ("/cad/apercu/4.stl", "/cad/apercu/..%2Fx.stl", "/cad/apercu/123.stl"):
                with self.subTest(chemin=chemin), self.assertRaises(urllib.error.HTTPError) as e:
                    urllib.request.urlopen(base + chemin, timeout=5)
                self.assertEqual(e.exception.code, 404)


class VisserieTest(unittest.TestCase):
    def test_caracteristiques_de_l_utilisateur_gardees(self):
        n = ca.valider({"pieces": [{"nom": "Vis", "forme": "screw", "tete": "CHC", "position": [0, 0, 0],
                                    "dimensions": {"diametre_nominal": 10, "length": 40, "pitch": 1.5,
                                                   "diametre_inferieur": 8.16}}]})
        p = n["pieces"][0]
        self.assertEqual((p["forme"], p["tete"], p["categorie"]), ("vis", "cylindrique", "mecanique"))
        self.assertEqual(p["dimensions"], {"diametre": 10.0, "longueur": 40.0, "pas": 1.5,
                                           "diametre_mineur": 8.16})
        code = ca.generer_script(n)
        compile(code, "piece.py", "exec")
        self.assertIn("def filet(", code)                     # script autonome
        self.assertIn("vis(10.0, 40.0, 1.5, tete='cylindrique', diametre_mineur=8.16)", code)
        self.assertFalse(ca.est_conceptuelle(n))

    def test_valeurs_dictees_imposees_au_modele(self):
        n = ca.valider({"pieces": [{"nom": "Vis", "forme": "vis",
                                    "dimensions": {"diametre": 12, "longueur": 40, "pas": 1.5}}]})
        m, corrections = ca.imposer_caracteristiques(
            n, "une vis, diamètre nominal 12 mm, diamètre inférieur 9,85 mm, pas de 1,75, longueur 50 mm")
        self.assertEqual(m["pieces"][0]["dimensions"],
                         {"diametre": 12.0, "longueur": 50.0, "pas": 1.75, "diametre_mineur": 9.85})
        self.assertEqual(len(corrections), 3)
        self.assertEqual(ca.imposer_caracteristiques(n, "fais-la plus jolie"), (n, []))

    def test_formes_mal_choisies_corrigees(self):
        n = ca.valider({"pieces": [
            piece("Fuselage", longueur=200, largeur=80, hauteur=60),
            {"nom": "Pale principale 1", "forme": "tube", "dimensions": {"diametre": 10, "epaisseur": 1,
             "hauteur": 300}, "sur": {"piece": "Fuselage", "cote": "dessus"}},
            {"nom": "Poutre de queue", "forme": "cylindre", "dimensions": {"diametre": 12, "hauteur": 250},
             "sur": {"piece": "Fuselage", "cote": "arriere"}},
        ]})
        m, corrections = ca.corriger_formes(n)
        pale, poutre = m["pieces"][1], m["pieces"][2]
        self.assertEqual((pale["forme"], pale["dimensions"]["longueur"]), ("boite", 300))
        self.assertEqual(poutre["rotation"], [0, -90, 0])
        x0, x1, *_ , z0, z1 = ca.boite_monde(poutre)
        self.assertAlmostEqual(x1, -100, places=3)              # part de l'arriere du fuselage...
        self.assertAlmostEqual(x0, -350, places=3)              # ...et s'etend vers -X
        self.assertEqual(len(corrections), 2)

    def test_filetage_incoherent_refuse(self):
        for dims, attendu in (({"diametre": 10, "longueur": 40, "pas": 7}, "pas"),
                              ({"diametre": 10, "longueur": 40, "pas": 1.5, "diametre_mineur": 12},
                               "diametre mineur")):
            with self.subTest(dims=dims), self.assertRaises(ValueError) as e:
                ca.valider({"pieces": [{"nom": "V", "forme": "vis", "dimensions": dims}]})
            self.assertIn(attendu, str(e.exception))

    def test_boulon_traversant_non_deplace(self):
        n = ca.valider({"pieces": [
            piece("Platine", longueur=40, largeur=30, hauteur=5),
            {"nom": "Vis", "forme": "vis", "dimensions": {"diametre": 10, "longueur": 30, "pas": 1.5},
             "position": [0, 0, -15]},
            {"nom": "Ecrou", "forme": "ecrou", "dimensions": {"diametre": 10, "pas": 1.5},
             "position": [0, 0, -8]},
        ]})
        m, ajustements = ca.placer(n)
        self.assertEqual(ajustements, [])
        self.assertEqual([p["position"] for p in m["pieces"]], [[0, 0, 0], [0, 0, -15], [0, 0, -8]])
        self.assertTrue(ca.est_conceptuelle(n))


class DialogueValidationTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(cad._ETAT.update, dict(cad._ETAT))
        self.addCleanup(cad._SCRIPT.update, dict(cad._SCRIPT))
        cad._ETAT.update(statut="pret", attente_validation=time.time())
        cad._SCRIPT["nomenclature"] = {"pieces": [{"nom": "Doigt index"}]}

    def test_oui_valide_et_rien_avant(self):
        for phrase in ("oui", "Oui, c'est parfait", "je valide", "c'est bon tu peux exporter",
                       "Jarvis, valide"):
            with self.subTest(phrase=phrase):
                self.assertEqual(cad.router_conception(phrase), ("valider_piece", {}))
        cad._ETAT["attente_validation"] = 0.0          # aucune question posee : « oui » ne vaut rien
        self.assertIsNone(cad.router_conception("oui"))
        self.assertEqual(cad.router_conception("valide la pièce"), ("valider_piece", {}))

    def test_modification_et_refus(self):
        self.assertEqual(cad.router_conception("non, rallonge la vis de 10 mm"),
                         ("modifier_piece", {"instruction": "rallonge la vis de 10 mm"}))
        self.assertEqual(cad.router_conception("ajoute un trou de 5 mm au centre"),
                         ("modifier_piece", {"instruction": "ajoute un trou de 5 mm au centre"}))
        self.assertEqual(cad.router_conception("allonge le doigt index"),
                         ("modifier_piece", {"instruction": "allonge le doigt index"}))
        self.assertEqual(cad.router_conception("Non, remplace la tête par une tête fraisée"),
                         ("modifier_piece", {"instruction": "remplace la tête par une tête fraisée"}))
        self.assertEqual(cad.router_conception("non"), ("refuser_apercu", {}))

    def test_les_autres_demandes_passent(self):
        for phrase in ("mets de la musique", "change de chanson", "quelle heure est-il",
                       "ajoute du lait a la liste de courses"):
            with self.subTest(phrase=phrase):
                self.assertIsNone(cad.router_conception(phrase))

    def test_conception_toujours_directe(self):
        cad._ETAT["statut"] = "vide"
        for phrase in ("modélise-moi une vis M10 de 40 mm au pas de 1,5",
                       "Jarvis, je voudrais que tu me modélises une vis de diamètre nominal 10",
                       "conçois un hélicoptère", "dessine-moi un rotor en 3D",
                       "tu peux me concevoir un boulon M8"):
            with self.subTest(phrase=phrase):
                d = cad.router_conception(phrase)
                self.assertEqual(d[0], "concevoir_piece")
                self.assertNotIn("Jarvis", d[1]["description"])

    def test_outils_cao_sans_second_tour_llm(self):
        from core import registre
        self.assertLessEqual({"concevoir_piece", "modifier_piece", "valider_piece", "vue_eclatee",
                              "refuser_apercu"}, registre.noms_finaux())


class ModificationRateeTest(unittest.TestCase):
    def test_l_apercu_precedent_reste_validable(self):
        self.addCleanup(cad._ETAT.update, dict(cad._ETAT))
        self.addCleanup(cad._SCRIPT.update, dict(cad._SCRIPT))
        cad._SCRIPT.update(code="assemblage = []", nomenclature={"nom": "Vis", "pieces": []})
        cad._ETAT.update(statut="pret", description="une vis M10", mode="assemblage")
        with patch.object(cad, "_indisponible", return_value=None), \
                patch.object(cad, "_purger_travail"), patch.object(cad, "ouvrir_fenetre_apercu"), \
                patch.object(cad, "_parler") as parler, \
                patch.object(cad, "boucle_assemblage",
                             return_value=(False, "", Path("x"), "Le modele de langage ne repond pas (500).", None)):
            cad.modifier_piece("rallonge la vis")
            cad._TACHE["fil"].join(5)
        self.assertEqual((cad._ETAT["statut"], cad._ETAT["description"]), ("pret", "une vis M10"))
        self.assertIn("apercu precedent", parler.call_args[0][0])
        self.assertEqual(cad.router_conception("oui"), ("valider_piece", {}))


class OllamaCaoTest(unittest.TestCase):
    def test_vram_liberee_puis_json_impose(self):
        appels = []

        class Rep:
            status_code, text = 200, ""

            def __init__(self, data):
                self.data = data

            def json(self):
                return self.data

            def raise_for_status(self):
                pass

        def get(url, timeout):
            return Rep({"models": [{"name": "qwen3.5:4b"}, {"name": "qwen3:8b"}]})

        def post(url, json, timeout):
            appels.append((url.rsplit("/", 1)[-1], json, timeout))
            return Rep({"message": {"content": '{"pieces": []}'}})

        import sys
        from types import SimpleNamespace
        faux = SimpleNamespace(get=get, post=post, Timeout=TimeoutError)
        with patch.dict(sys.modules, {"requests": faux}), \
                patch.object(cad, "_modele_local", return_value="qwen3:8b"), \
                patch.object(cad, "reglage", lambda c, d=None: d):
            texte = cad._demander_texte("sys", [{"role": "user", "content": "une vis"}], assemblage=True)
        self.assertEqual(texte, '{"pieces": []}')
        self.assertEqual(appels[0][:2], ("generate", {"model": "qwen3.5:4b", "keep_alive": 0}))
        nom, corps, delai = appels[-1]
        self.assertEqual((nom, corps["model"], corps["format"], delai), ("chat", "qwen3:8b", "json", 300))
        self.assertEqual(len(appels), 2)                     # le modele de la CAO reste charge


@unittest.skipUnless(cad.docker_pret()[0], "Docker ou l'image jarvis-cadquery absent")
class ConteneurAssemblageTest(unittest.TestCase):
    def test_apercu_par_composant_et_step_nomme(self):
        n = ca.valider(ca.extraire_json(ca.SYSTEME_ASSEMBLAGE[ca.SYSTEME_ASSEMBLAGE.index("```json"):]))
        n, ajustements = ca.placer(n)
        travail = Path(tempfile.mkdtemp(dir=ROOT / "output"))
        self.addCleanup(shutil.rmtree, travail, ignore_errors=True)
        code = ca.generer_script(n, ajustements)
        self.assertEqual(cad.executer_dans_docker(travail, code, "apercu"), (True, ""))
        infos = json.loads((travail / "infos.json").read_text(encoding="utf-8"))
        self.assertEqual(len(infos["pieces"]), len(n["pieces"]))
        self.assertTrue(all((travail / f"apercu_{p['fichier']}.stl").is_file() for p in infos["pieces"]))
        self.assertEqual(cad.executer_dans_docker(travail, code, "export", ["step"]), (True, ""))
        step = (travail / "piece.step").read_text(errors="replace")
        self.assertIn("Roue motrice gauche", step)          # exemple du robot (le plus long)

    def test_vis_filetee_reelle(self):
        n = ca.valider({"nom": "Vis", "pieces": [
            {"nom": "Vis H M6x16", "forme": "vis", "dimensions": {"diametre": 6, "longueur": 16, "pas": 1},
             "position": [0, 0, 0]}]})
        travail = Path(tempfile.mkdtemp(dir=ROOT / "output"))
        self.addCleanup(shutil.rmtree, travail, ignore_errors=True)
        code = ca.generer_script(n)
        self.assertEqual(cad.executer_dans_docker(travail, code, "apercu"), (True, ""))
        infos = json.loads((travail / "infos.json").read_text(encoding="utf-8"))
        dz = infos["pieces"][0]["dimensions"][2]
        self.assertAlmostEqual(dz, 16 + 0.65 * 6, delta=0.3)     # tige + tete hexagonale
        self.assertGreater(infos["faces"], 15)                  # helice, pas un simple cylindre

    def test_piece_a_plusieurs_corps_eclatable(self):
        travail = Path(tempfile.mkdtemp(dir=ROOT / "output"))
        self.addCleanup(shutil.rmtree, travail, ignore_errors=True)
        code = ('result = cq.Workplane("XY").box(10, 10, 2).union('
                'cq.Workplane("XY").box(4, 4, 4).translate((20, 0, 0)))\n')
        self.assertEqual(cad.executer_dans_docker(travail, code, "apercu"), (True, ""))
        infos = json.loads((travail / "infos.json").read_text(encoding="utf-8"))
        self.assertEqual([p["nom"] for p in infos["pieces"]], ["Corps 1", "Corps 2"])
        self.assertEqual(cad.executer_dans_docker(travail, code, "export", ["step"]), (True, ""))


if __name__ == "__main__":
    unittest.main()
