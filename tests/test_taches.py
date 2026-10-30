"""Listes de taches et notes : stockage SQLite persistant, ajout, affichage, cocher,
retirer / remettre, vider (confirmation), routage, pont iPhone et anciennes fonctions."""
import importlib
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import taches as t
from core import registre
from tools import notes
from tools import taches as tt


class Base(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        p = patch.object(t, "FICHIER", self.d / "taches.sqlite")
        p.start()
        self.addCleanup(p.stop)
        for etat in (tt._AFFICHEE, tt._CHOIX, tt._RETRAIT):
            self.addCleanup(etat.update, dict(etat))
        tt._AFFICHEE.update(ids=[], t=0.0)
        tt._CHOIX.update(action="", ids=[], t=0.0)
        tt._RETRAIT.update(t=0.0)


class StockageTest(Base):
    def test_persiste_entre_les_sessions(self):
        t.ajouter("appeler le dentiste")
        importlib.reload(tt)                                    # « nouvelle session »
        self.assertEqual([e.texte for e in t.elements("tache")], ["appeler le dentiste"])
        self.assertTrue((self.d / "taches.sqlite").is_file())

    def test_trouver_tolere_les_variantes(self):
        t.ajouter("poster le courrier")
        t.ajouter("acheter des piles AA")
        self.assertEqual([e.texte for e in t.trouver("le courrier")], ["poster le courrier"])
        self.assertEqual([e.texte for e in t.trouver("pile")], ["acheter des piles AA"])
        self.assertEqual(t.trouver("dentiste"), [])

    def test_rien_n_est_efface_pour_de_bon(self):
        e = t.ajouter("du lait", liste="courses")
        t.supprimer(e.id)
        self.assertEqual(t.elements("tache", "courses"), [])
        t.restaurer(e.id)
        self.assertEqual(len(t.elements("tache", "courses")), 1)

    def test_donnees_jamais_versionnees(self):
        racine = Path(__file__).resolve().parents[1]
        self.assertEqual(subprocess.run(["git", "check-ignore", "-q", "donnees/taches.sqlite"],
                                        cwd=racine).returncode, 0)


class OutilsTest(Base):
    def test_ajout_affichage_cocher(self):
        self.assertIn("Tu as 1 element a faire", tt.ajouter_tache("appeler le dentiste"))
        tt.ajouter_tache("poster le courrier")
        tt.ajouter_tache("du lait", "courses")
        texte = tt.afficher_taches()
        self.assertIn("3 choses a faire : 1, appeler le dentiste (taches)", texte)
        self.assertIn("« poster le courrier » est cochee", tt.terminer_tache("courrier"))
        self.assertIn("« appeler le dentiste » est cochee", tt.terminer_tache(numero=1))
        self.assertIn("1 chose a faire : 1, du lait", tt.afficher_taches("courses"))
        self.assertIn("Rien a faire", tt.afficher_taches("taches"))

    def test_rappel_avec_heure_honnete(self):
        texte = tt.ajouter_tache("payer le loyer (demain à 9h)")
        self.assertIn("je ne sais pas encore te le rappeler a une heure precise", texte)

    def test_plusieurs_correspondances_demande_lequel(self):
        tt.ajouter_tache("appeler maman")
        tt.ajouter_tache("appeler le garage")
        texte = tt.terminer_tache("appeler")
        self.assertIn("Lequel", texte)
        self.assertEqual(tt.router_taches("le deuxième"), ("terminer_tache", {"numero": 2}))
        self.assertIn("« appeler le garage » est cochee", tt.terminer_tache(numero=2))

    def test_retirer_puis_remettre(self):
        tt.ajouter_tache("du lait et des oeufs", "courses")
        self.assertIn("J'ai retire « du lait et des oeufs »", tt.enlever_element("lait"))
        self.assertEqual(tt.router_taches("remets-le"), ("remettre_element", {"texte": ""}))
        self.assertIn("C'est remis", tt.remettre_element())

    def test_vider_demande_confirmation(self):
        outil = registre.get("vider_liste")
        self.assertTrue(outil.confirmation)
        self.assertEqual(outil.annonce({"liste": "courses"}), "Je vide ta liste de courses")
        tt.ajouter_tache("du pain", "courses")
        self.assertIn("1 element retire", tt.vider_liste("courses"))

    def test_notes_et_pont_iphone(self):
        self.assertIn("C'est note dans tes notes", notes.noter("le code du portail est 1234", "notes"))
        notes.ajouter_note("une video sur les moteurs", "idees", source="iPhone")
        cat, _ = notes.ajouter_note("acheter du pain", source="iPhone")      # categorie devinee
        self.assertEqual(cat, "courses")
        self.assertEqual(t.elements("tache", "courses")[0].source, "iPhone")
        self.assertIn("2 notes", tt.afficher_notes())
        self.assertIn("une video sur les moteurs", notes.sortir_idee())
        self.assertIn("3 chose(s)", notes.notes_du_jour())


class RoutageTest(Base):
    def test_phrases(self):
        cas = {
            "ajoute appeler le dentiste à ma liste de tâches": ("ajouter_tache", {"texte": "appeler le dentiste", "liste": "taches"}),
            "mets du lait sur ma liste de courses": ("ajouter_tache", {"texte": "du lait", "liste": "courses"}),
            "rappelle-moi de poster le courrier": ("ajouter_tache", {"texte": "poster le courrier", "liste": "taches"}),
            "rappelle-moi demain à 9h de payer le loyer": ("ajouter_tache", {"texte": "payer le loyer (demain à 9h)", "liste": "taches"}),
            "note que le code du portail est 1234": ("noter", {"contenu": "le code du portail est 1234", "categorie": "notes"}),
            "note cette idée : une vidéo sur les drones": ("noter", {"contenu": "une vidéo sur les drones", "categorie": "idees"}),
            "qu'est-ce que j'ai à faire ?": ("afficher_taches", {"liste": ""}),
            "ma liste de courses": ("afficher_taches", {"liste": "courses"}),
            "montre mes notes": ("afficher_notes", {"liste": ""}),
            "vide ma liste de courses": ("vider_liste", {"liste": "courses"}),
        }
        for phrase, attendu in cas.items():
            with self.subTest(phrase=phrase):
                self.assertEqual(tt.router_taches(phrase), attendu)

    def test_cocher_et_retirer_seulement_si_ca_existe(self):
        t.ajouter("poster le courrier")
        self.assertEqual(tt.router_taches("j'ai fini le courrier"), ("terminer_tache", {"texte": "le courrier"}))
        self.assertEqual(tt.router_taches("enlève le courrier"), ("enlever_element", {"texte": "courrier"}))
        for phrase in ("j'ai fini le film", "enlève le son", "remets la musique", "remets", "quelle heure est-il"):
            with self.subTest(phrase=phrase):
                self.assertIsNone(tt.router_taches(phrase))


if __name__ == "__main__":
    unittest.main()
