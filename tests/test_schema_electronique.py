"""Schemas electroniques (SchemDraw) : bac a sable de l'executeur, controles de lisibilite,
exemples de la consigne, boucle ecris -> lance -> repare (modele simule), modification a la
voix, routage et vue HUD. Aucun appel au modele de langage, aucune fenetre ouverte."""
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import registre
from core import schema_executer as X
from core.routage_intentions import decider_prioritaire
from tools import schema_electronique as S

ROOT = Path(__file__).resolve().parents[1]

DIVISEUR = """with schemdraw.Drawing() as d:
    d.config(unit=3, fontsize=12)
    v = elm.SourceV().up().label('Vin\\n12 V')
    r1 = elm.Resistor().right().label('R1\\n10 kΩ')
    elm.Dot()
    r2 = elm.Resistor().down().label('R2\\n4,7 kΩ', loc='bottom')
    elm.Line().left().tox(v.start)
    elm.Ground().at(v.start)
    elm.Line().at(r1.end).right(2)
    elm.Dot(open=True).label('Vout', loc='right')
"""


class Base(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)

    def lancer(self, code):
        return S.executer(code, self.d / "travail")


class BacASableTest(Base):
    def test_codes_dangereux_refuses_avant_execution(self):
        for code in ("import os\nwith schemdraw.Drawing() as d: pass",
                     "with schemdraw.Drawing() as d:\n    open('x.txt', 'w')",
                     "with schemdraw.Drawing() as d:\n    x = d.__class__",
                     "with schemdraw.Drawing() as d:\n    f = (i for i in []).gi_frame",
                     "with schemdraw.Drawing() as d:\n    d.save('C:/x.svg')",
                     "with schemdraw.Drawing() as d:\n    '{0.__class__}'.format(d)",
                     "with schemdraw.Drawing(file='x.svg') as d: pass",
                     "with schemdraw.Drawing() as d:\n    getattr(d, 'save')",
                     "with schemdraw.Drawing() as d:\n    eval('1')"):
            with self.subTest(code=code.splitlines()[-1]):
                with self.assertRaises(ValueError):
                    X.verifier(X.nettoyer(code))

    def test_imports_fournis_retires(self):
        code = X.nettoyer("import schemdraw\nimport schemdraw.elements as elm\n" + DIVISEUR)
        self.assertNotIn("import", code)
        X.verifier(code)

    def test_seuls_les_composants_sont_visibles(self):
        ok, erreur = self.lancer("with schemdraw.Drawing() as d:\n    x = schemdraw.elements\n")
        self.assertFalse(ok)
        self.assertIn("AttributeError", erreur)

    def test_boucle_infinie_coupee(self):
        with patch.object(S, "_timeout", return_value=5):
            ok, erreur = self.lancer("with schemdraw.Drawing() as d:\n    while True:\n        pass\n")
        self.assertFalse(ok)
        self.assertIn("depasse", erreur)


class ExecuterTest(Base):
    def test_diviseur_en_svg_avec_symboles_iec(self):
        ok, infos = self.lancer(DIVISEUR)
        self.assertTrue(ok, infos)
        self.assertEqual(infos["composants"], {"SourceV": 1, "ResistorIEC": 2})
        svg = (self.d / "travail" / "schema.svg").read_text(encoding="utf-8")
        self.assertTrue(svg.lstrip().startswith("<svg"))
        self.assertNotIn("<script", svg)

    def test_texte_d_etiquette_echappe(self):
        ok, _ = self.lancer(DIVISEUR.replace("Vout", "<script>alert(1)</script>"))
        self.assertTrue(ok)
        self.assertNotIn("<script>", (self.d / "travail" / "schema.svg").read_text(encoding="utf-8"))

    def test_composant_accepte_a_la_place_d_un_point(self):
        code = DIVISEUR.replace("elm.Ground().at(v.start)", "elm.Ground().at(v)")
        ok, infos = self.lancer(code)
        self.assertTrue(ok, infos)

    def test_tous_les_exemples_de_la_consigne_sont_valides(self):
        blocs = re.findall(r"```python\n(.*?)```", S.SYSTEME_SCHEMA, re.S)
        self.assertGreaterEqual(len(blocs), 6)
        for i, code in enumerate(blocs):
            with self.subTest(exemple=i):
                ok, infos = self.lancer(code)
                self.assertTrue(ok, infos)


class LisibiliteTest(Base):
    def refus(self, code, motif):
        # Un vrai non-circuit est refuse ; un defaut de trace est dessine quand meme et
        # signale (la boucle garde la meilleure version : jamais d'impasse).
        ok, resultat = self.lancer("with schemdraw.Drawing() as d:\n    d.config(unit=3)\n" + code)
        signale = resultat if not ok else " ".join(resultat.get("defauts") or [])
        self.assertIn(motif, signale)

    def test_blocs_au_lieu_de_composants(self):
        self.refus("    elm.Rect(corner1=(0, 0), corner2=(4, 2))\n"
                   "    elm.Label().at((2, 1)).label('partie puissance')\n", "pas un schema de circuit")

    def test_chevauchement(self):
        self.refus("    elm.SourceV().up()\n    elm.Resistor().right().label('R1')\n"
                   "    elm.Resistor().at((0.5, 3)).right().label('R2')\n", "se chevauchent")

    def test_fil_en_diagonale(self):
        self.refus("    v = elm.SourceV().up()\n    r = elm.Resistor().right()\n"
                   "    elm.Line().at(r.end).to(v.start)\n", "diagonale")

    def test_borne_reliee_a_rien(self):
        self.refus("    elm.SourceV().up()\n    elm.Resistor().right()\n"
                   "    elm.Diode().at((10, 0)).right().label('D1')\n", "reliee a rien")

    def test_fil_qui_pend(self):
        self.refus("    v = elm.SourceV().up()\n    elm.Resistor().right()\n    elm.Resistor().down()\n"
                   "    elm.Line().tox(v.start)\n    elm.Line().at((3, 0)).down(2)\n", "dans le vide")

    def test_fil_qui_court_circuite_un_composant(self):
        self.refus("    v = elm.SourceV().up()\n    r = elm.Resistor().right()\n    elm.Resistor().down()\n"
                   "    elm.Line().tox(v.start)\n    elm.Line().at(v.start).to(v.end)\n", "traverse")


class BoucleTest(Base):
    def setUp(self):
        super().setUp()
        for cible, valeur in ((S, "dossier_sortie"), (S, "_afficher"), (S, "ouvrir_vue")):
            p = patch.object(cible, valeur, {"dossier_sortie": lambda: self.d / "schemas",
                                             "_afficher": lambda chemin: True,
                                             "ouvrir_vue": lambda: True}[valeur])
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(S._SCRIPT.update, dict(S._SCRIPT))
        self.addCleanup(S._ETAT.update, dict(S._ETAT))
        S._SCRIPT.update(code="", description="")
        S._ETAT.update(statut="vide", fichier="", t_pret=0.0)

    def test_ecris_lance_repare_puis_enregistre(self):
        reponses = iter(["```python\nwith schemdraw.Drawing() as d:\n    elm.Resistr()\n```",
                         f"```python\n{DIVISEUR}```"])
        historiques = []

        def modele(historique):
            historiques.append(list(historique))
            return S.extraire_code(next(reponses))
        with patch.object(S, "_demander_code", side_effect=modele):
            texte = S.dessiner_schema("dessine un diviseur de tension")
        self.assertIn("Le schema est pret : 2 resistances, 1 source de tension", texte)
        self.assertIn("Resistr", historiques[1][-1]["content"])          # erreur renvoyee au modele
        fichiers = sorted(p.suffix for p in (self.d / "schemas").iterdir() if p.is_file())
        self.assertEqual(fichiers, [".py", ".svg"])
        self.assertFalse(any((self.d / "schemas" / ".travail").iterdir()))   # travail nettoye

    def test_echec_honnete_apres_les_essais(self):
        with patch.object(S, "_demander_code", return_value="with schemdraw.Drawing() as d:\n    elm.Rien()\n"), \
                patch.object(S, "_tentatives", return_value=2):
            texte = S.dessiner_schema("un circuit")
        self.assertIn("Je n'ai pas reussi", texte)
        self.assertEqual(S.etat_public()["statut"], "erreur")

    def test_modification_repart_du_script_courant(self):
        with patch.object(S, "_demander_code", return_value=DIVISEUR):
            S.dessiner_schema("dessine un diviseur de tension")
        vus = []

        def modele(historique):
            vus.append(historique[0]["content"])
            return DIVISEUR.replace("4,7 kΩ", "3,3 kΩ")
        with patch.object(S, "_demander_code", side_effect=modele):
            texte = S.modifier_schema("mets R2 a 3,3 kilo-ohms")
        self.assertIn("Schema modifie", texte)
        self.assertIn("elm.Resistor().right()", vus[0])
        self.assertIn("mets R2 a 3,3 kilo-ohms", vus[0])
        self.assertEqual(len([p for p in (self.d / "schemas").glob("*.svg")]), 2)   # l'ancien est garde

    def test_modification_ratee_garde_le_schema(self):
        with patch.object(S, "_demander_code", return_value=DIVISEUR):
            S.dessiner_schema("dessine un diviseur de tension")
        avant = S.etat_public()["fichier"]
        with patch.object(S, "_demander_code", return_value="with schemdraw.Drawing() as d:\n    elm.Rien()\n"), \
                patch.object(S, "_tentatives", return_value=1):
            texte = S.modifier_schema("ajoute un truc")
        self.assertIn("le schema precedent est toujours", texte)
        self.assertEqual(S.etat_public()["fichier"], avant)

    def test_modification_kicad_repart_de_la_conception(self):
        conception = {"titre": "Alim", "composants": [{"ref": "R1"}], "connexions": {}}
        with patch.dict(S._SCRIPT, {"code": "", "description": "Alim", "conception": conception}), \
                patch.object(S, "_produire_kicad", return_value="Schema modifie.") as produire, \
                patch.object(S, "_produire") as ancien:
            self.assertEqual(S.modifier_schema("ajoute une LED"), "Schema modifie.")
        ancien.assert_not_called()
        demande = produire.call_args.args[0]
        self.assertIn('"R1"', demande)
        self.assertIn("ajoute une LED", demande)
        self.assertIn("version-", str(produire.call_args.args[2]))     # l'ancienne reste intacte

    def test_modification_kicad_ratee_garde_le_schema(self):
        with patch.dict(S._SCRIPT, {"code": "", "description": "Alim", "conception": {"titre": "A"}}), \
                patch.object(S, "_produire_kicad", return_value=None):
            self.assertIn("schema precedent est intact", S.modifier_schema("ajoute un truc"))

    def test_sans_schema_pas_de_modification(self):
        self.assertIn("pas encore de schema", S.modifier_schema("ajoute une LED"))


class RoutageTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(S._SCRIPT.update, dict(S._SCRIPT))
        self.addCleanup(S._ETAT.update, dict(S._ETAT))
        S._SCRIPT.update(code="", description="")
        S._ETAT.update(t_pret=0.0)

    def test_nouveaux_schemas(self):
        for phrase in ("fais-moi le schéma d'une commande de MOSFET", "dessine un diviseur de tension",
                       "schéma d'un redressement avec transformateur", "Jarvis, dessine-moi un filtre RC passe-bas"):
            with self.subTest(phrase=phrase):
                self.assertEqual(decider_prioritaire(phrase).outil, "dessiner_schema")

    def test_modifications_seulement_avec_un_schema_affiche(self):
        phrases = ("ajoute une résistance de pull-up", "remplace le bipolaire par un MOSFET",
                   "mets un condensateur de découplage")
        for phrase in phrases:
            self.assertIsNone(S.router_schema(phrase))
        S._SCRIPT["code"] = DIVISEUR
        S._ETAT["t_pret"] = __import__("time").time()
        for phrase in phrases:
            with self.subTest(phrase=phrase):
                self.assertEqual(S.router_schema(phrase), ("modifier_schema", {"instruction": phrase}))

    def test_autres_demandes_ignorees(self):
        for phrase in ("fais le montage de la vidéo", "dessine un chat", "ajoute du lait à ma liste de courses",
                       "ajoute un trou de 5 mm", "concois une pièce avec une résistance"):
            with self.subTest(phrase=phrase):
                self.assertIsNone(S.router_schema(phrase))


class OutilsEtVueTest(unittest.TestCase):
    def test_niveau_n1_local(self):
        for nom in ("dessiner_schema", "modifier_schema", "afficher_schemas"):
            outil = registre.get(nom)
            self.assertFalse(outil.confirmation, nom)
            self.assertFalse(outil.mcp_expose, nom)

    def test_vue_ne_sert_que_des_svg_par_leur_nom(self):
        for nom in ("../config.yaml", "..\\x.svg", "a/b.svg", "x.py", "", ".svg"):
            with self.subTest(nom=nom):
                self.assertIsNone(S.chemin_schema(nom))

    def test_routes_du_hud(self):
        source = (ROOT / "hud.py").read_text(encoding="utf-8")
        for route in ('"/schema"', '"/api/schema/etat"', '"/schema/fichier/"'):
            self.assertIn(route, source)
        self.assertTrue((ROOT / "web" / "hud_schema.html").is_file())

    def test_resume_parle(self):
        self.assertEqual(S.resume_composants({"ResistorIEC": 2, "NFet": 1}), "2 resistances, 1 MOSFET canal N")


if __name__ == "__main__":
    unittest.main()
