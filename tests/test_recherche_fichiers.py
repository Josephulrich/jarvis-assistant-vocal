"""Recherche de fichiers sur le PC : mots-cles, classement, liste et choix, PC avant Internet."""
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from core import fichiers_locaux as fl
from core import recherche_fichiers as rf
from tools import recherche


class Base(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        fichiers = {
            "Documents/STM/STM32F4/stm32f407vg datasheet.pdf": 100,
            "Documents/Cours/Curriculum vitae.docx": 300,
            "Documents/Candidatures/CV-Ingenieur.pdf": 200,
            "Documents/Projets/Moteur/4 Stroke Engine.STEP": 50,
            "Documents/Projets/Moteur/4 Stroke Engine - Piston ring-7.STL": 40,
            "Documents/Projets/node_modules/datasheet stm32 cache.pdf": 10,   # ignore
            "Telechargements/fiche technique LM317.pdf": 20,
            "Bureau/notes.txt": 5,
        }
        for nom, age in fichiers.items():
            f = self.d / nom
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(b"x")
            t = time.time() - age * 3600
            os.utime(f, (t, t))
        self.lieux = [self.d / "Documents", self.d / "Telechargements", self.d / "Bureau"]
        for cible, valeur in ((rf, "dossiers_prioritaires"), (rf, "index_disponible")):
            p = patch.object(cible, valeur, (lambda: self.lieux) if valeur == "dossiers_prioritaires"
                             else (lambda: False))
            p.start()
            self.addCleanup(p.stop)
        noms = {"telechargements": "Telechargements", "bureau": "Bureau", "documents": "Documents",
                "images": "Images", "videos": "Videos", "musique": "Musique"}
        p = patch.object(fl, "dossier_connu", lambda cle: self.d / noms[cle])
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(recherche._CHOIX.update, dict(recherche._CHOIX))
        self.addCleanup(recherche._WEB.update, dict(recherche._WEB))
        recherche._CHOIX.update(fichiers=[], t=0.0)
        recherche._WEB.update(requete="", t=0.0)


class ChercherTest(Base):
    def test_mots_cles_et_synonymes(self):
        self.assertEqual(rf.mots_cles("trouve ma fiche technique du LM317")[0][0], "datasheet")
        self.assertIn("engine", rf.mots_cles("ouvre le fichier du moteur")[0])
        self.assertEqual(rf.mots_cles("où est mon CV"), [["cv", "resume", "curriculum"]])

    def test_resultats_classes(self):
        noms = lambda q: [t.chemin.name for t in rf.chercher(q).fichiers]      # noqa: E731
        self.assertEqual(noms("trouve ma datasheet STM32"), ["stm32f407vg datasheet.pdf"])
        self.assertEqual(noms("la fiche technique du LM317"), ["fiche technique LM317.pdf"])
        self.assertEqual(noms("mon cv"), ["CV-Ingenieur.pdf", "Curriculum vitae.docx"])
        self.assertEqual(noms("le moteur")[0], "4 Stroke Engine.STEP")         # un fichier, pas le dossier
        self.assertEqual(noms("le fichier moteur engine")[0], "4 Stroke Engine.STEP")
        self.assertEqual(noms("xyzzy"), [])

    def test_tolerante_mots_separes_variantes(self):
        """Le cas reel : « avis d'imposition 2026 » -> Avis_d_impot_2026_sur_les_revenus_2025.pdf."""
        for nom in ("Citoyennete FR/Avis_d_impot_2026_sur_les_revenus_2025.pdf",
                    "Citoyennete FR/Avis d'imposition 2024.pdf",
                    "Citoyennete FR/Doc locatif/Avis_d_impot_2026_sur_les_revenus_2025_filigrane.pdf",
                    "Citoyennete FR/Titre de séjour/Attestation_DECISION-favorable.pdf"):
            f = self.d / "Documents" / nom
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(b"x")
        res = rf.chercher("trouve mon avis d’imposition 2026")
        noms = [t.chemin.name for t in res.fichiers]
        self.assertEqual(noms[0], "Avis_d_impot_2026_sur_les_revenus_2025.pdf")    # le plus court
        self.assertEqual(noms[1], "Avis_d_impot_2026_sur_les_revenus_2025_filigrane.pdf")               # sous-dossier
        self.assertEqual(res.total, 2)                                              # tous les mots
        self.assertIn("Avis d'imposition 2024.pdf", noms)                           # 2 mots sur 3
        self.assertEqual([t.chemin.name for t in rf.chercher("2026 impot avis").fichiers][:2],
                         noms[:2])                                                  # desordre
        self.assertEqual([t.chemin.name for t in rf.chercher("attestation decision favorable").fichiers],
                         ["Attestation_DECISION-favorable.pdf"])                    # casse, _ et -

    def test_pas_de_fausse_racine(self):
        (self.d / "Documents/Cours/usbd_msc_data stm32.c").write_bytes(b"x")
        noms = [t.chemin.name for t in rf.chercher("datasheet stm32").fichiers]
        self.assertNotIn("usbd_msc_data stm32.c", noms)                          # data != datasheet
        self.assertEqual(rf._correspond("imposition", ["impot"], "impot"), 0.7)   # meme racine
        self.assertEqual(rf._correspond("decl", ["declaration"], "declaration"), 0.85)
        self.assertEqual(rf._correspond("26", ["2026"], "2026"), 0.0)

    def test_dans_un_dossier_en_profondeur(self):
        profond = self.d / "Documents/Admin/2026/Impots/Archives"
        profond.mkdir(parents=True)
        (profond / "avis_impot.pdf").write_bytes(b"x")
        res = rf.chercher("cherche l'avis dans le dossier Impots")
        self.assertEqual(res.dossier_cible, self.d / "Documents/Admin/2026/Impots")
        self.assertEqual([t.chemin.name for t in res.fichiers], ["avis_impot.pdf"])
        contenu = rf.chercher("qu'est-ce qu'il y a dans le dossier Admin")
        self.assertEqual((contenu.total, contenu.fichiers[0].chemin.name), (1, "avis_impot.pdf"))
        self.assertIsNone(rf.trouver_dossier("dossier inexistant xyz"))

    def test_budget_depasse_signale(self):
        with patch.object(rf, "reglage", lambda c, d=None: 1e-9 if c == "recherche.budget" else d):
            self.assertTrue(rf.chercher("datasheet").incomplet)

    def test_index_puis_recents(self):
        index = self.d / "index.sqlite"
        with patch.object(rf, "INDEX", index):
            rf.construire_index(self.lieux)
            rf._CONSTRUCTION["fil"].join(10)
            (self.d / "Telechargements" / "datasheet stm32 nouvelle.pdf").write_bytes(b"x")
            with patch.object(rf, "index_disponible", lambda: True):
                res = rf.chercher("datasheet stm32")
        self.assertEqual(res.source, "index")
        self.assertIn("datasheet stm32 nouvelle.pdf", [t.chemin.name for t in res.fichiers])


class OutilTest(Base):
    def test_plusieurs_resultats_liste_puis_choix(self):
        texte = recherche.chercher_fichier("où est mon CV")
        self.assertIn("1, CV-Ingenieur.pdf, dans", texte)
        self.assertIn("Lequel j'ouvre", texte)
        self.assertEqual(recherche.router_recherche("le deuxième"), ("ouvrir_resultat",
                                                                     {"numero": 2, "explorateur": False}))
        with patch.object(recherche, "ouvrir", return_value="ouvert") as ouvrir:
            self.assertEqual(recherche.ouvrir_resultat(2), "ouvert")
        self.assertEqual(ouvrir.call_args.args[0].name, "Curriculum vitae.docx")

    def test_un_seul_resultat(self):
        self.assertIn("Je l'ouvre ?", recherche.chercher_fichier("ma datasheet STM32"))
        self.assertEqual(recherche.router_recherche("oui"), ("ouvrir_resultat",
                                                             {"numero": 1, "explorateur": False}))
        with patch.object(recherche, "ouvrir", return_value="ouvert") as ouvrir:
            recherche.chercher_fichier("ma datasheet STM32", action="ouvrir")
        ouvrir.assert_called_once()

    def test_rien_trouve_puis_internet_seulement_sur_accord(self):
        texte = recherche.chercher_fichier("ma facture EDF")
        self.assertIn("Je n'ai pas trouve ce fichier sur ton PC", texte)
        self.assertIn("Veux-tu que je cherche sur Internet ?", texte)
        self.assertEqual(recherche.router_recherche("oui"), ("chercher_web", {"requete": "ma facture EDF"}))
        self.assertIsNone(recherche.router_recherche("oui"))              # une seule fois

    def test_ouverture_selon_le_type(self):
        step = self.d / "Documents/Projets/Moteur/4 Stroke Engine.STEP"
        with patch("tools.cad.afficher_fichier_3d", return_value="3D") as cad, \
                patch("tools.fichiers.ouvrir_document", return_value="doc") as doc, \
                patch("os.startfile") as startfile:
            self.assertEqual(recherche.ouvrir(step), "3D")
            self.assertEqual(recherche.ouvrir(self.d / "Bureau/notes.txt"), "doc")
            recherche.ouvrir(self.d / "Documents/Projets/Moteur")
        cad.assert_called_once()
        doc.assert_called_once()
        startfile.assert_called_once()


class RoutageTest(Base):
    def test_le_pc_d_abord(self):
        for phrase in ("trouve ma datasheet STM32", "où est mon CV", "cherche mon rapport de stage",
                       "retrouve la fiche technique du LM317", "où j'ai mis mes photos de vacances",
                       "trouve le fichier du moteur"):
            with self.subTest(phrase=phrase):
                self.assertEqual(recherche.router_recherche(phrase)[0], "chercher_fichier")

    def test_ce_qui_n_est_pas_un_fichier(self):
        for phrase in ("trouve-moi un restaurant à Nantes", "cherche la datasheet du LM317 sur internet",
                       "cherche la météo de demain", "trouve un bon film", "quelle heure est-il"):
            with self.subTest(phrase=phrase):
                self.assertIsNone(recherche.router_recherche(phrase))

    def test_index_a_la_voix(self):
        self.assertEqual(recherche.router_recherche("construis l'index des fichiers"),
                         ("construire_index_fichiers", {}))

    def test_ouvre_un_fichier_sans_type_passe_par_la_recherche(self):
        from tools import fichiers
        self.assertEqual(fichiers.router_fichiers("ouvre le fichier du moteur"),
                         ("chercher_fichier", {"recherche": "ouvre le fichier du moteur", "action": "ouvrir"}))
        self.assertEqual(fichiers.router_fichiers("ouvre mon cv")[0], "chercher_fichier")


if __name__ == "__main__":
    unittest.main()
