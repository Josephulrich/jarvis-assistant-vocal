"""Le modele choisit l'outil d'apres le sens ; une phrase privee ne part jamais au cloud."""
import unittest
from unittest.mock import patch

from core import aiguilleur, llm, registre, tri_cloud
from core.llm import Bloc, ProviderLLM, Reponse


def reglages(**autres):
    valeurs = {"aiguilleur.actif": True, "aiguilleur.modele": "gemma4:cloud", "ollama.cerveau_cloud": True,
               "ollama.modele": "granite4.2:8b", **autres}
    return lambda c, d=None: valeurs.get(c, d)


class ChoixTests(unittest.TestCase):
    def setUp(self):
        registre.charger_outils()
        tri_cloud._VERDICTS.clear()
        self.addCleanup(tri_cloud._VERDICTS.clear)

    def _choisir(self, phrase, reponse, historique=()):
        with patch.object(aiguilleur, "reglage", reglages()), \
                patch.object(aiguilleur, "_demander", return_value=reponse) as demander:
            return aiguilleur.choisir(phrase, historique), demander

    def test_inactif_par_defaut(self):
        with patch.object(aiguilleur, "reglage", lambda c, d=None: d), \
                patch.object(aiguilleur, "_demander") as demander:
            self.assertIsNone(aiguilleur.choisir("Bonjour"))
        demander.assert_not_called()

    def test_demande_de_redaction_sans_outil(self):
        choix, demander = self._choisir("Écris-moi un code Python.", {"outil": "aucun", "prive": False})
        self.assertEqual(choix.outil, aiguilleur.AUCUN)
        self.assertEqual(demander.call_args.args[0], "gemma4:cloud")

    def test_phrase_privee_jamais_envoyee_au_cloud(self):
        choix, demander = self._choisir("Envoie un mail à Marie, je suis malade.",
                                        {"outil": "preparer_mail", "prive": False})
        self.assertEqual(demander.call_args.args[0], "granite4.2:8b")
        self.assertTrue(choix.prive)                     # le marqueur prime sur le modele
        self.assertNotIn("generer_image", demander.call_args.args[3])   # outils prives seulement

    def test_verdict_transmis_au_tri_de_confidentialite(self):
        self._choisir("Écris-moi une lettre de motivation.", {"outil": "aucun", "prive": False})
        self.assertFalse(tri_cloud.question_sensible("Écris-moi une lettre de motivation."))
        self._choisir("Rappelle ce que je t'ai confié hier.", {"outil": "aucun", "prive": True})
        self.assertTrue(tri_cloud.question_sensible("Rappelle ce que je t'ai confié hier."))

    def test_nom_ecrit_comme_un_appel(self):
        choix, _ = self._choisir("Ajoute du lait.", {"outil": "listes.ajouter(lait)", "prive": True})
        self.assertEqual(choix.outil, "listes")

    def test_operation_ramenee_a_sa_facade(self):
        choix, _ = self._choisir("Note que je dois appeler Paul.", {"outil": "noter", "prive": True})
        self.assertEqual(choix.outil, "listes")

    def test_outil_inconnu_rend_la_main_aux_routes(self):
        self.assertIsNone(self._choisir("Fais un truc.", {"outil": "invente", "prive": False})[0])

    def test_panne_du_modele_rend_la_main_aux_routes(self):
        with patch.object(aiguilleur, "reglage", reglages()), \
                patch.object(aiguilleur, "_demander", side_effect=OSError("reseau")):
            self.assertIsNone(aiguilleur.choisir("Bonjour"))

    def test_reponse_vide_retentee_une_fois(self):
        with patch.object(aiguilleur, "reglage", reglages()), \
                patch.object(aiguilleur, "_demander", side_effect=[ValueError("vide"),
                                                                   {"outil": "aucun", "prive": False}]):
            self.assertEqual(aiguilleur.choisir("Bonjour").outil, aiguilleur.AUCUN)

    def test_recommence_vise_la_tache_en_cours(self):
        with patch.object(aiguilleur, "reglage", reglages()), \
                patch.object(aiguilleur, "_demander") as demander:
            self.assertIsNone(aiguilleur.choisir("Recommence"))
        demander.assert_not_called()

    def test_contexte_sans_echange_prive_ni_resultat(self):
        historique = [{"role": "user", "content": "Lis mes mails."},
                      {"role": "assistant", "content": "Un mail de ta banque."},
                      {"role": "user", "content": "Peux-tu me dire qui a peint le tableau Guernica en 1937 ?"},
                      {"role": "assistant", "content": "Picasso."},
                      {"role": "user", "content": "Et la Joconde ?"}]
        contexte = aiguilleur._contexte(historique)
        self.assertIn("Picasso", contexte)
        self.assertNotIn("banque", contexte)


class ReponseTests(unittest.TestCase):
    """Le choix du modele commande les routes et les outils proposes."""

    def setUp(self):
        registre.charger_outils()

    def _repondre(self, choix, phrase="Lis mes mails."):
        import jarvis
        recus = []

        class Modele(ProviderLLM):
            nom = "Ollama"

            def repondre(self, systeme, historique, outils):
                recus.append({o["name"] for o in outils})
                return Reponse("end", [Bloc("text", text="D'accord.")])

        with patch("core.llm.llm", return_value=Modele()), \
                patch("core.aiguilleur.choisir", return_value=choix), \
                patch.object(jarvis, "_repondre_route_prioritaire_commune", return_value="ROUTE") as route, \
                patch.object(jarvis, "_hud"), patch.object(jarvis, "dire"), \
                patch.object(jarvis.config, "reglage",
                             side_effect=lambda c, d=None: False if c == "assistant.parole_en_flux" else d):
            jarvis._INTERRUPTION.clear()
            texte = jarvis.repondre([{"role": "user", "content": phrase}])
        return texte, recus, route

    def test_sans_choix_les_routes_classiques_decident(self):
        texte, _, route = self._repondre(None)
        self.assertEqual(texte, "ROUTE")
        route.assert_called_once()

    def test_le_choix_court_circuite_les_mots_cles(self):
        choix = aiguilleur.Choix(aiguilleur.AUCUN, False, "gemma4:cloud")
        texte, recus, route = self._repondre(choix, "Écris-moi un code Python.")
        self.assertEqual(texte, "D'accord.")
        route.assert_not_called()
        self.assertIn("chercher_web", recus[0])          # il peut toujours verifier un fait
        self.assertNotIn("listes", recus[0])

    def test_outil_choisi_expose_meme_masque_au_modele_local(self):
        _, recus, _ = self._repondre(aiguilleur.Choix("lire_mails", True, "granite4.2:8b"))
        self.assertIn("lire_mails", recus[0])

    def test_facade_choisie_exposee(self):
        _, recus, _ = self._repondre(aiguilleur.Choix("maison", False, "gemma4:cloud"), "Allume le salon.")
        self.assertIn("maison", recus[0])


class FournisseurTests(unittest.TestCase):
    def test_verdict_public_garde_le_cloud_malgre_un_mot(self):
        tri_cloud._VERDICTS.clear()
        self.addCleanup(tri_cloud._VERDICTS.clear)
        tri_cloud.noter_verdict("Ajoute une note de musique au poème.", False)
        with patch.object(llm, "reglage", lambda c, d=None: {
                "ollama.cerveau_cloud": True, "ollama.modele": "granite4.2:8b",
                "ollama.modele_cloud": "gemma4:cloud"}.get(c, d)):
            f = llm.OllamaProvider()
        f._preparer("s", [{"role": "user", "content": "Ajoute une note de musique au poème."}])
        self.assertEqual(f._modele_actif(), "gemma4:cloud")


if __name__ == "__main__":
    unittest.main()
