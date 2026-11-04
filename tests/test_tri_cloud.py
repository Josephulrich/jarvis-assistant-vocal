"""Avec un cerveau cloud, les donnees privees restent sur le PC : aucun chemin ne les envoie."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from core import llm, registre, tri_cloud
from core.llm import Bloc


def fournisseur():
    reglages = {"ollama.cerveau_cloud": True, "ollama.modele": "granite4.2:8b",
                "ollama.modele_cloud": "gpt-oss:120b-cloud", "ollama.num_gpu": 34}
    with patch.object(llm, "reglage", lambda c, d=None: reglages.get(c, d)):
        return llm.OllamaProvider()


def tour_mail():
    return [{"role": "user", "content": "Lis mes mails."},
            {"role": "assistant", "content": [Bloc("tool_use", id="1", name="lire_mails", input={})]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "1", "content": "SECRET"}]},
            {"role": "assistant", "content": "Tu as un mail de ta banque."}]


class MarquageTests(unittest.TestCase):
    def test_passage_local_jamais_envoye_au_cloud(self):
        consigne = "A" + tri_cloud.local("MEMOIRE") + "B" + tri_cloud.cloud("LIMITE")
        self.assertEqual(tri_cloud.pour_modele(consigne, True), "ABLIMITE")
        self.assertEqual(tri_cloud.pour_modele(consigne, False), "AMEMOIREB")

    def test_texte_vide_sans_balise(self):
        self.assertEqual(tri_cloud.local(""), "")


class TriTests(unittest.TestCase):
    def setUp(self):
        registre.charger_outils()

    def test_questions_sensibles(self):
        for q in ("Lis mes mails.", "Quel est le solde de mon compte bancaire ?",
                  "Ajoute une note pour demain", "Résume mon CV", "Quel est mon rendez-vous de lundi ?"):
            with self.subTest(q):
                self.assertTrue(tri_cloud.question_sensible(q))

    def test_questions_publiques(self):
        for q in ("Qui a peint Guernica ?", "Quel temps fait-il à Paris ?", "Salut Jarvis."):
            with self.subTest(q):
                self.assertFalse(tri_cloud.question_sensible(q))

    def test_outil_sensible_garde_le_tour_en_local_meme_si_la_question_semble_anodine(self):
        historique = [{"role": "user", "content": "Vérifie ça, s'il te plaît."},
                      {"role": "assistant", "content": [Bloc("tool_use", id="1", name="lire_mails", input={})]},
                      {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "1", "content": "SECRET"}]}]
        rester, _ = tri_cloud.trier(historique)
        self.assertTrue(rester)

    def test_relance_courte_d_un_tour_sensible_reste_locale(self):
        rester, _ = tri_cloud.trier(tour_mail() + [{"role": "user", "content": "Et le deuxième ?"}])
        self.assertTrue(rester)

    def test_tour_sensible_retire_de_ce_qui_part_au_cloud(self):
        question = {"role": "user", "content": "Explique-moi le théorème de Pythagore s'il te plaît, avec un exemple simple."}
        rester, public = tri_cloud.trier(tour_mail() + [question])
        self.assertFalse(rester)
        self.assertEqual(public, [question])
        self.assertNotIn("SECRET", str(public))


class FournisseurTests(unittest.TestCase):
    def setUp(self):
        registre.charger_outils()

    def _appel(self, historique, systeme="Consigne" + tri_cloud.local(" MEMOIRE")):
        f = fournisseur()
        envois = []

        def chat(messages, tools, nudge=None):
            envois.append((f._modele_actif(), messages, f._options()))
            return {"message": {"content": "ok"}}

        with patch.object(f, "_chat_modele", side_effect=chat), \
                patch.object(llm, "reglage", lambda c, d=None: 34 if c == "ollama.num_gpu" else d):
            f.repondre(systeme, historique, [])
        return envois[0]

    def test_question_publique_au_cloud_sans_memoire_ni_couches_gpu(self):
        modele, messages, options = self._appel([{"role": "user", "content": "Qui a peint Guernica ?"}])
        self.assertEqual(modele, "gpt-oss:120b-cloud")
        self.assertNotIn("MEMOIRE", str(messages))
        self.assertNotIn("num_gpu", options)

    def test_demande_sensible_au_local_avec_memoire_et_couches_gpu(self):
        modele, messages, options = self._appel([{"role": "user", "content": "Lis mes mails."}])
        self.assertEqual(modele, "granite4.2:8b")
        self.assertIn("MEMOIRE", str(messages))
        self.assertEqual(options["num_gpu"], 34)

    def test_tour_sensible_passe_jamais_envoye_au_cloud(self):
        question = "Explique-moi le théorème de Pythagore s'il te plaît, avec un exemple simple."
        modele, messages, _ = self._appel(tour_mail() + [{"role": "user", "content": question}])
        self.assertEqual(modele, "gpt-oss:120b-cloud")
        self.assertNotIn("SECRET", str(messages))
        self.assertNotIn("banque", str(messages))

    def test_cerveau_local_lit_toute_la_consigne_sans_balise(self):
        with patch.object(llm, "reglage", lambda c, d=None: {"ollama.modele": "granite4.2:8b"}.get(c, d)):
            f = llm.OllamaProvider()
        systeme, _ = f._preparer("A" + tri_cloud.local("B"), [])
        self.assertEqual(systeme, "AB")

    def test_reflexion_selon_le_modele(self):
        with patch.object(llm, "reglage", lambda c, d=None: False if c == "ollama.think" else d):
            self.assertEqual(llm.reflexion_ollama("gpt-oss:120b-cloud"), "low")
            self.assertIs(llm.reflexion_ollama("granite4.2:8b"), False)


class FichiersTests(unittest.TestCase):
    def test_un_document_reste_sur_le_pc(self):
        import sys
        from unittest.mock import MagicMock

        from tools import fichiers
        reponse = MagicMock(status_code=200)
        reponse.json.return_value = {"message": {"content": "Resume."}}
        faux = MagicMock()
        faux.post.return_value = reponse
        with patch("core.routage.mode_actuel", return_value="local"), \
                patch.object(llm, "OllamaProvider", return_value=SimpleNamespace(
                    modele="gpt-oss:120b-cloud", secours="granite4.2:8b", hote="http://127.0.0.1:11434")), \
                patch.dict(sys.modules, {"requests": faux}):
            fichiers._demander_modele("Systeme.", "Contenu prive.")
        self.assertEqual(faux.post.call_args.kwargs["json"]["model"], "granite4.2:8b")


if __name__ == "__main__":
    unittest.main()
