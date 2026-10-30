"""Assistant du quotidien : localisation sans ville par defaut, questions avant de supposer,
recherche web (simulee), ton et honnetete (prix, liens, noms), routage, vue HUD."""
import json
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from core import quotidien as q
from tools import quotidien as tq

RESULTATS = [
    {"titre": "Kenwood Prospero+ robot patissier", "url": "https://www.darty.com/kenwood",
     "extrait": "Robot patissier Kenwood a 199,99 € chez Darty", "site": "darty.com"},
    {"titre": "Comparatif robots patissiers 2026", "url": "https://www.lesnumeriques.com/robots",
     "extrait": "Le Moulinex Masterchef Gourmet est le meilleur rapport qualite prix, vers 149 euros",
     "site": "lesnumeriques.com"},
]


class Base(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        for cible, nom, valeur in ((q, "FICHIER", self.d / "quotidien.json"),
                                   (tq, "ouvrir_vue", lambda: None)):
            p = patch.object(cible, nom, valeur)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(tq._ATTENTE.update, dict(tq._ATTENTE))
        tq._ATTENTE.update(outil="", args={}, t=0.0)
        web = patch.object(q, "chercher_web", return_value=list(RESULTATS))
        self.chercher = web.start()
        self.addCleanup(web.stop)
        modele = patch("tools.fichiers._demander_modele", return_value=(
            "Chez Darty, le Kenwood Prospero+ est un bon choix. Voir https://www.darty.com/kenwood [1]. "
            "Quel est ton budget ?"))
        self.repondre = modele.start()
        self.addCleanup(modele.stop)


class LocalisationTest(Base):
    def test_aucune_ville_par_defaut(self):
        self.assertIsNone(q.localisation())
        self.assertEqual(tq.chercher_lieu("un restaurant japonais"), tq.QUESTION_LIEU)
        self.chercher.assert_not_called()                          # rien n'est suppose
        self.assertEqual(tq._ATTENTE["outil"], "chercher_lieu")

    def test_la_reponse_relance_la_recherche(self):
        tq.chercher_lieu("un restaurant japonais")
        self.assertEqual(tq.router_quotidien("Nantes, dans un rayon de 3 km"),
                         ("definir_localisation", {"ville": "Nantes", "rayon": "3 km"}))
        texte = tq.definir_localisation("Nantes", "3 km")
        self.assertIn("tu es a Nantes", texte)
        self.assertIn("Kenwood", texte)
        requetes = [c.args[0] for c in self.chercher.call_args_list]
        self.assertIn("restaurant japonais Nantes", requetes)

    def test_rayon_demande_puis_retenu(self):
        q.definir("Bordeaux")
        self.assertIn("rayon de combien de kilometres", tq.chercher_lieu("une boulangerie"))
        q.definir(rayon="quartier")
        self.assertIn("Kenwood", tq.chercher_lieu("une boulangerie"))

    def test_localisation_ancienne_confirmee(self):
        q.definir("Lyon", "5 km")
        donnees = q._lire()
        donnees["maj"] = time.time() - 10 * 86400
        q.FICHIER.write_text(json.dumps(donnees), encoding="utf-8")
        self.assertIn("La derniere fois, tu etais a Lyon", tq.chercher_lieu("une pharmacie"))
        self.assertEqual(tq.router_quotidien("oui toujours"), ("definir_localisation", {"confirme": True}))

    def test_nouvelle_ville_oublie_l_ancien_rayon(self):
        q.definir("Nantes", "3 km")
        self.assertEqual(q.definir("Bordeaux")["rayon"], "")

    def test_extraction(self):
        cas = {"je suis à Lyon maintenant": ("Lyon", ""),
               "je suis arrivé à Bordeaux, cherche dans un rayon de 5 km": ("Bordeaux", "5 km"),
               "je suis en Belgique à Bruxelles": ("Bruxelles", ""),
               "Paris, dans mon quartier": ("Paris", "quartier"),
               "à Marseille, ville entière": ("Marseille", "ville entiere"),
               "je suis à la maison": ("", "")}
        for phrase, attendu in cas.items():
            with self.subTest(phrase=phrase):
                self.assertEqual((q.extraire_ville(phrase), q.extraire_rayon(phrase)), attendu)


class ReponseTest(Base):
    def test_produit_prix_liens_et_voix(self):
        texte = tq.chercher_produit("je cherche un robot pâtissier pas cher")
        self.assertNotIn("http", texte)                          # jamais d'adresse lue a voix haute
        self.assertNotIn("[1]", texte)
        self.assertIn("Les liens sont a l'ecran", texte)
        envoye = self.repondre.call_args.args[1]
        self.assertIn("de 149 a 199.99 euros", envoye)            # fourchette d'apres les extraits
        self.assertIn("darty.com", envoye)
        requetes = [c.args[0] for c in self.chercher.call_args_list]
        self.assertIn("robot patissier pas cher prix", requetes)   # « pas cher » garde son sens
        etat = tq.etat_public()
        self.assertEqual((etat["statut"], len(etat["sources"]), etat["prix"]), ("pret", 2, [149.0, 199.99]))

    def test_web_indisponible_aucune_invention(self):
        self.chercher.side_effect = RuntimeError("la recherche web a echoue (ConnectError)")
        texte = tq.chercher_produit("un aspirateur")
        self.assertIn("Je n'ai pas pu chercher sur le web", texte)
        self.repondre.assert_not_called()

    def test_nom_absent_des_sources_signale(self):
        self.repondre.return_value = "Essaie la Boulangerie Paul Merry ou le Kenwood Prospero."
        texte = tq.chercher_produit("un robot")
        self.assertIn("je n'ai pas retrouve « Boulangerie Paul Merry »", texte)
        self.assertNotIn("« Kenwood Prospero »", texte)

    def test_recette_sans_localisation_ne_demande_rien(self):
        tq.proposer_recette("un plat avec des courgettes")
        requetes = [c.args[0] for c in self.chercher.call_args_list]
        self.assertEqual(requetes, ["recette plat avec courgettes"])
        q.definir("Lyon", "ville entiere")
        self.chercher.reset_mock()
        tq.proposer_recette("un curry japonais")
        self.assertIn("epicerie japonais Lyon", [c.args[0] for c in self.chercher.call_args_list])


class RoutageTest(Base):
    def test_phrases(self):
        cas = {
            "je suis à Lyon maintenant": "definir_localisation",
            "trouve-moi un bon restaurant japonais pas loin": "chercher_lieu",
            "une pharmacie ouverte près de moi": "chercher_lieu",
            "je cherche un robot pâtissier pas cher": "chercher_produit",
            "qu'est-ce que je cuisine ce soir avec des courgettes ?": "proposer_recette",
            "où suis-je pour toi ?": "ma_localisation",
        }
        for phrase, outil in cas.items():
            with self.subTest(phrase=phrase):
                self.assertEqual(tq.router_quotidien(phrase)[0], outil)
        self.assertTrue(tq.router_quotidien("où acheter des chaussures de trail près de moi")[1]["pres_de_moi"])
        self.assertEqual(tq.router_quotidien("trouve un bon restaurant à Lille")[1]["ville"], "Lille")
        for phrase in ("quelle heure est-il", "je suis en train de travailler", "trouve ma datasheet STM32",
                       "je suis à court d'idées"):
            with self.subTest(phrase=phrase):
                self.assertIsNone(tq.router_quotidien(phrase))


class DonneesTest(unittest.TestCase):
    def test_localisation_jamais_versionnee(self):
        racine = Path(__file__).resolve().parents[1]
        self.assertEqual(subprocess.run(["git", "check-ignore", "-q", "donnees/quotidien.json"],
                                        cwd=racine).returncode, 0)

    def test_prix(self):
        self.assertEqual(q.prix_dans("de 129,99 € a 1 299 euros, promo 89€"), [129.99, 1299.0, 89.0])


if __name__ == "__main__":
    unittest.main()
