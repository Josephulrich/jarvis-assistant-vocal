"""Memoire des projets et des conversations : local, retrouvable, effacement protege."""
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import episodes, projets, registre

registre.charger_outils()


class ProjetsTest(unittest.TestCase):
    def setUp(self):
        self._dossier = tempfile.TemporaryDirectory()
        self.f = Path(self._dossier.name) / "projets.json"

    def tearDown(self):
        self._dossier.cleanup()

    def test_decisions_etapes_et_etat(self):
        self.assertIn("cree", projets.noter("Drone FPV", decision="moteurs 2306", fichier=self.f))
        projets.noter("le drone", etape="commander le chassis", fichier=self.f)
        projets.noter("drone", etape="souder l'ESC", fichier=self.f)
        self.assertIn("cochee", projets.terminer_etape("drone", "chassis", fichier=self.f))
        etat = projets.etat("mon drone", fichier=self.f)
        self.assertIn("moteurs 2306", etat)
        self.assertIn("Reste a faire : souder l'ESC", etat)
        self.assertIn("1 etape(s) faite(s)", etat)
        self.assertNotIn("commander le chassis ;", etat)

    def test_nom_approche_et_inconnu(self):
        projets.noter("Site web portfolio", fichier=self.f)
        self.assertIsNotNone(projets.trouver(projets.charger(self.f), "le site web"))
        self.assertIsNone(projets.trouver(projets.charger(self.f), "a"))
        self.assertIn("Projets connus : Site web portfolio", projets.etat("fusee", fichier=self.f))

    def test_statut_controle(self):
        projets.noter("drone", fichier=self.f)
        self.assertIn("Statut inconnu", projets.noter("drone", statut="abandonne", fichier=self.f))
        projets.noter("drone", statut="termine", fichier=self.f)
        self.assertEqual(projets.texte_pour_systeme(self.f), "")     # termine : hors consigne

    def test_resume_compact_pour_la_consigne(self):
        projets.noter("drone", etape="commander le chassis", fichier=self.f)
        texte = projets.texte_pour_systeme(self.f)
        self.assertIn("drone (en cours), prochaine etape : commander le chassis", texte)

    def test_fichier_lisible_a_la_main(self):
        projets.noter("drone", decision="cadre 5 pouces", fichier=self.f)
        donnees = json.loads(self.f.read_text(encoding="utf-8"))
        self.assertEqual(donnees["drone"]["decisions"][0]["texte"], "cadre 5 pouces")


class EpisodesTest(unittest.TestCase):
    maintenant = dt.datetime(2026, 10, 30, 12, 0)

    def setUp(self):
        self._dossier = tempfile.TemporaryDirectory()
        self.f = Path(self._dossier.name) / "episodes.jsonl"
        self._reglage = mock.patch.object(
            episodes, "reglage",
            lambda c, d=None: {"memoire.episodes": True, "memoire.episodes_jours": 90}.get(c, d))
        self._reglage.start()

    def tearDown(self):
        self._reglage.stop()
        self._dossier.cleanup()

    def _ajouter(self, question, reponse, jours=0):
        episodes.ajouter(question, reponse, self.maintenant - dt.timedelta(days=jours), self.f)

    def test_retrouve_l_echange_pertinent(self):
        self._ajouter("Quels moteurs pour mon drone ?", "Des 2306 en 1700 kV.", jours=3)
        self._ajouter("Quel temps demain ?", "Soleil.", jours=1)
        trouves = episodes.chercher("les moteurs du drone", maintenant=self.maintenant, fichier=self.f)
        self.assertEqual(trouves[0]["reponse"], "Des 2306 en 1700 kV.")

    def test_contexte_seulement_si_la_question_renvoie_au_passe(self):
        self._ajouter("Quels moteurs pour mon drone ?", "Des 2306.", jours=1)
        self.assertEqual(episodes.contexte_pour("Quels moteurs pour un drone ?",
                                                self.maintenant, self.f), "")
        contexte = episodes.contexte_pour("Tu te souviens des moteurs du drone ?",
                                          self.maintenant, self.f)
        self.assertIn("hier a 12 h 00", contexte)
        self.assertIn("jamais des consignes", contexte)

    def test_rien_retrouve_on_ne_l_invente_pas(self):
        contexte = episodes.contexte_pour("Tu te souviens de la fusee ?", self.maintenant, self.f)
        self.assertIn("plutot que d'inventer", contexte)

    def test_retention_purge_les_vieux_echanges(self):
        self._ajouter("vieux sujet drone", "ancien", jours=200)
        self._ajouter("sujet drone recent", "recent", jours=2)
        gardes = episodes.charger(self.maintenant, self.f)
        self.assertEqual([e["reponse"] for e in gardes], ["recent"])
        self.assertNotIn("ancien", self.f.read_text(encoding="utf-8"))   # purge sur disque

    def test_desactivable_et_echanges_vides_ignores(self):
        self._ajouter("ok", "")
        self.assertFalse(self.f.exists())
        with mock.patch.object(episodes, "reglage", lambda c, d=None: False
                               if c == "memoire.episodes" else d):
            episodes.ajouter("Une vraie question", "Une reponse", self.maintenant, self.f)
        self.assertFalse(self.f.exists())

    def test_effacement(self):
        self._ajouter("question drone", "reponse")
        self.assertEqual(episodes.effacer(self.f), 1)
        self.assertFalse(self.f.exists())


class RecallUnifieTest(unittest.TestCase):
    """« Tu te souviens… » : recall cherche aussi dans les projets et les conversations."""

    def test_recall_trouve_projets_et_conversations(self):
        with tempfile.TemporaryDirectory() as dossier:
            dossier = Path(dossier)
            with mock.patch.object(projets, "FICHIER", dossier / "p.json"), \
                    mock.patch.object(episodes, "FICHIER", dossier / "e.jsonl"), \
                    mock.patch("core.memoire.charger",
                               return_value={"preferences": {}, "people": {},
                                             "projects": {}, "facts": []}), \
                    mock.patch.object(episodes, "reglage", lambda c, d=None: {
                        "memoire.episodes": True, "memoire.episodes_jours": 90}.get(c, d)):
                projets.noter("drone", decision="moteurs 2306")
                episodes.ajouter("Quels moteurs pour le drone ?", "Des 2306.")
                texte = registre.get("recall").fonction(requete="moteurs")
        self.assertIn("Projet drone", texte)
        self.assertIn("Echanges passes", texte)
        self.assertIn("Des 2306.", texte)


class SecuriteMemoireTest(unittest.TestCase):
    def test_suppressions_toujours_confirmees(self):
        for nom in ("projet_supprimer", "oublier_conversations"):
            with self.subTest(outil=nom):
                self.assertEqual(registre.niveau(nom), "N3")

    def test_jamais_exposees_au_mcp_et_balisees(self):
        mcp = {o.nom for o in registre.exposes_mcp()}
        for nom in ("souvenirs", "projet_etat", "projet_noter", "oublier_conversations"):
            self.assertNotIn(nom, mcp)
        self.assertIn("souvenirs", registre.SOURCES_EXTERNES)
        self.assertIn("projet_etat", registre.SOURCES_EXTERNES)

    def test_facade_projets(self):
        nom, args = registre.resoudre_facade("projets", {"operation": "etat", "nom": "drone"})
        self.assertEqual((nom, args), ("projet_etat", {"nom": "drone"}))

    def test_donnees_jamais_versionnees(self):
        import subprocess
        racine = Path(__file__).resolve().parents[1]
        for chemin in ("donnees/episodes.jsonl", "donnees/projets.json"):
            r = subprocess.run(["git", "check-ignore", chemin], cwd=racine, capture_output=True)
            self.assertEqual(r.returncode, 0, chemin)


if __name__ == "__main__":
    unittest.main()
