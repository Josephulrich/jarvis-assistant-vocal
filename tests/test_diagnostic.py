"""Diagnostic des systemes : controles isoles, synthese parlee courte, lecture seule."""
import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from core import diagnostic as D
from core import registre

registre.charger_outils()


class MesuresTest(unittest.TestCase):
    def setUp(self):
        D.reinitialiser_mesures()

    def test_mediane_des_dernieres_mesures(self):
        self.assertIsNone(D.mediane("premier_son"))
        for s in (1.0, 2.0, 9.0):
            D.noter("premier_son", s)
        self.assertEqual(D.mediane("premier_son"), 2.0)

    def test_reactivite_lente_signalee(self):
        D.noter("premier_son", 4.2)
        r = D.controle_reactivite(seuil=3.0)
        self.assertEqual(r.statut, D.ATTENTION)
        self.assertIn("4,2 s", r.detail)
        D.reinitialiser_mesures()
        D.noter("premier_son", 1.8)
        self.assertEqual(D.controle_reactivite().statut, D.OK)


class BilanTest(unittest.TestCase):
    def test_un_controle_qui_plante_ne_fait_pas_tomber_le_diagnostic(self):
        def controle_casse():
            raise RuntimeError("boum")

        def controle_ok():
            return D.Controle("voix", D.OK, "Piper.")

        resultats = D.bilan((controle_casse, controle_ok))
        self.assertEqual([r.statut for r in resultats], [D.ATTENTION, D.OK])
        self.assertIn("RuntimeError", resultats[0].detail)

    def test_tout_va_bien(self):
        texte = D.phrase([D.Controle("voix", D.OK, "Piper."),
                          D.Controle("reactivite", D.OK, "premier son en 2,1 s en moyenne."),
                          D.Controle("budget", D.OK, "0,12 € aujourd'hui."),
                          D.Controle("hermes", D.INACTIF, "non configuré.")])
        self.assertTrue(texte.startswith("Tous les systèmes sont opérationnels."))
        self.assertIn("premier son en 2,1 s", texte)
        self.assertIn("0,12 €", texte)
        self.assertNotIn("Hermes", texte)                 # inactif : pas un probleme

    def test_points_d_attention_et_pannes_d_abord(self):
        texte = D.phrase([D.Controle("cerveau", D.PANNE, "Ollama ne répond pas."),
                          D.Controle("machine", D.ATTENTION, "la mémoire vive est à 93 %.")])
        self.assertTrue(texte.startswith("1 système(s) en panne : le modèle, Ollama ne répond pas."))
        self.assertIn("La machine : la mémoire vive est à 93 %.", texte)

    def test_detail_une_ligne_par_systeme(self):
        lignes = D.detail([D.Controle("voix", D.OK, "Piper."),
                           D.Controle("disque", D.ATTENTION, "4 Go libres.")]).splitlines()
        self.assertEqual(len(lignes), 2)
        self.assertTrue(lignes[1].startswith("ATTENTION"))


class ControlesTest(unittest.TestCase):
    def test_journal_compte_les_erreurs_recentes_sans_lire_leur_contenu(self):
        maintenant = dt.datetime.now()
        vieux = (maintenant - dt.timedelta(hours=3)).strftime("%Y-%m-%d %H:%M:%S")
        recent = (maintenant - dt.timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M:%S")
        with tempfile.TemporaryDirectory() as dossier:
            journal = Path(dossier) / "jarvis.log"
            journal.write_text(f"{vieux}  ERROR  ancien\n{recent}  ERROR  recent\n"
                               f"{recent}  INFO  rien\n", encoding="utf-8")
            r = D.controle_journal(fichier=journal)
        self.assertEqual(r.statut, D.ATTENTION)
        self.assertIn("1 erreur(s)", r.detail)
        self.assertNotIn("recent", r.detail)

    def test_modele_local_non_charge(self):
        fournisseur = SimpleNamespace(nom="Ollama", modele="qwen3.5:4b", disponible=lambda: True)
        reponse = SimpleNamespace(json=lambda: {"models": []})
        with mock.patch("core.llm.llm", return_value=fournisseur), \
                mock.patch("core.routage.mode_actuel", return_value="local"), \
                mock.patch.dict(sys.modules, {"requests": SimpleNamespace(get=lambda *a, **k: reponse)}):
            r = D.controle_cerveau()
        self.assertEqual(r.statut, D.ATTENTION)
        self.assertIn("lente", r.detail)

    def test_ollama_injoignable(self):
        fournisseur = SimpleNamespace(nom="Ollama", modele="qwen3.5:4b", disponible=lambda: True)

        def refuse(*a, **k):
            raise ConnectionError()

        with mock.patch("core.llm.llm", return_value=fournisseur), \
                mock.patch("core.routage.mode_actuel", return_value="local"), \
                mock.patch.dict(sys.modules, {"requests": SimpleNamespace(get=refuse)}):
            self.assertEqual(D.controle_cerveau().statut, D.PANNE)

    def test_hermes_non_configure_n_est_pas_un_probleme(self):
        with mock.patch.object(D, "reglage", lambda c, d=None: ""):
            self.assertEqual(D.controle_hermes().statut, D.INACTIF)


class OutilTest(unittest.TestCase):
    def test_outil_n1_jamais_expose_au_mcp(self):
        self.assertEqual(registre.niveau("etat_systemes"), "N1")
        self.assertNotIn("etat_systemes", {o.nom for o in registre.exposes_mcp()})
        self.assertIn("etat_systemes", registre.noms_finaux())

    def test_phrases_reconnues(self):
        from tools.diagnostic import router_diagnostic
        for phrase in ("Jarvis, état des systèmes ?", "Fais un diagnostic.",
                       "Lance ton autodiagnostic", "Statut de tous les systèmes",
                       "Fais un check-up"):
            with self.subTest(phrase=phrase):
                self.assertEqual(router_diagnostic(phrase), ("etat_systemes", {}))
        for phrase in ("Quel est l'état de la route ?", "Diagnostique ma voiture"):
            with self.subTest(phrase=phrase):
                self.assertIsNone(router_diagnostic(phrase))

    def test_route_prioritaire(self):
        from core.routage_intentions import decider_prioritaire
        decision = decider_prioritaire("Jarvis, état des systèmes ?")
        self.assertEqual((decision.type, decision.outil), ("outil", "etat_systemes"))


if __name__ == "__main__":
    unittest.main()
