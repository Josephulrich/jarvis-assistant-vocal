"""Parole en flux : decoupage, garde-fous phrase par phrase et streaming des providers."""
import json
import sys
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from core import honnetete
from core.llm import Bloc, ClaudeProvider, OllamaProvider, OpenAIProvider, ProviderLLM, Reponse
from core.parole_flux import DecoupeurPhrases, ParoleFlux


def _flux(outils=0, interrompu=lambda: False, avant_premiere=None):
    joues = []
    flux = ParoleFlux(preparer=lambda t: ("audio", t), jouer=lambda t, a: joues.append((t, a)),
                      outils_executes=outils, interrompu=interrompu,
                      avant_premiere=avant_premiere)
    return flux, joues


class DecoupeurTests(unittest.TestCase):
    def test_phrases_rendues_des_qu_elles_sont_completes(self):
        d = DecoupeurPhrases()
        self.assertEqual(d.ajouter("Bonjour Jos"), [])
        self.assertEqual(d.ajouter("eph. Il fait "), ["Bonjour Joseph."])
        self.assertEqual(d.ajouter("beau ! Et toi"), ["Il fait beau !"])
        self.assertEqual(d.reste(), "Et toi")

    def test_ne_coupe_pas_les_nombres_decimaux(self):
        d = DecoupeurPhrases()
        self.assertEqual(d.ajouter("La section fait 2.5 mm2 au minimum. "),
                         ["La section fait 2.5 mm2 au minimum."])


class ParoleFluxTests(unittest.TestCase):
    def test_parle_phrase_par_phrase_dans_l_ordre(self):
        flux, joues = _flux()
        for fragment in ("Premiere phrase. ", "Deuxieme", " phrase. Fin"):
            flux(fragment)
        dit = flux.terminer()
        self.assertEqual([t for t, _ in joues], ["Premiere phrase.", "Deuxieme phrase.", "Fin"])
        self.assertEqual(joues[0][1], ("audio", "Premiere phrase."))
        self.assertEqual(dit, "Premiere phrase. Deuxieme phrase. Fin")
        self.assertTrue(flux.a_parle)
        self.assertIsNotNone(flux.premier_son)

    def test_amorce_artificielle_retiree_de_la_premiere_phrase(self):
        flux, joues = _flux()
        flux("Un instant. ")
        flux("Il est midi. ")
        flux.terminer()
        self.assertEqual([t for t, _ in joues], ["Il est midi."])

    def test_action_annoncee_sans_outil_jamais_prononcee(self):
        flux, joues = _flux(outils=0)
        flux("Bien sur. C'est fait, la musique est lancee. Bonne ecoute.")
        flux.terminer()
        self.assertEqual([t for t, _ in joues], ["Bien sur."])
        self.assertTrue(flux.suspect)
        self.assertTrue(honnetete.affirme_une_action("C'est fait, la musique est lancee."))

    def test_action_annoncee_apres_un_outil_est_prononcee(self):
        flux, joues = _flux(outils=1)
        flux("C'est fait, la musique est lancee.")
        flux.terminer()
        self.assertEqual(len(joues), 1)
        self.assertFalse(flux.suspect)

    def test_interruption_coupe_la_suite(self):
        coupe = threading.Event()
        flux, joues = _flux(interrompu=coupe.is_set)
        flux("Une. ")
        flux.attendre(timeout=0.01)
        coupe.set()
        flux("Deux. Trois.")
        flux.terminer()
        self.assertNotIn("Trois.", [t for t, _ in joues])

    def test_avant_premiere_appele_une_seule_fois_avant_la_lecture(self):
        ordre = []
        joues = []
        flux = ParoleFlux(preparer=lambda t: None,
                          jouer=lambda t, a: (ordre.append("joue"), joues.append(t)),
                          avant_premiere=lambda: ordre.append("avant"))
        flux("A. B. C.")
        flux.terminer()
        self.assertEqual(ordre, ["avant", "joue", "joue", "joue"])

    def test_clore_ne_bloque_pas_et_reste_jete_sur_demande(self):
        flux, joues = _flux()
        flux("Phrase complete. Debut sans fin")
        flux.clore(prononcer_reste=False)
        flux.attendre()
        self.assertEqual([t for t, _ in joues], ["Phrase complete."])


class ProvidersFluxTests(unittest.TestCase):
    def test_repli_par_defaut_emet_le_texte_complet(self):
        class Fixe(ProviderLLM):
            def repondre(self, systeme, historique, outils):
                return Reponse("end", [Bloc("text", text="Bonjour.")])
        recu = []
        rep = Fixe().repondre_flux("s", [], [], recu.append)
        self.assertEqual(recu, ["Bonjour."])
        self.assertEqual(rep.stop_reason, "end")

    def test_openai_stream_relaie_les_deltas_et_garde_les_outils(self):
        final = SimpleNamespace(
            output_text="Je regarde.",
            output=[SimpleNamespace(type="function_call", call_id="c1",
                                    name="capture_screen", arguments=json.dumps({}))],
            usage=None)
        evenements = [SimpleNamespace(type="response.output_text.delta", delta="Je "),
                      SimpleNamespace(type="response.output_text.delta", delta="regarde."),
                      SimpleNamespace(type="response.completed", response=final)]
        appels = {}

        def create(**kwargs):
            appels.update(kwargs)
            return iter(evenements)

        p = OpenAIProvider.__new__(OpenAIProvider)
        p.modele, p.qualite = "gpt-test", False
        p.client = SimpleNamespace(responses=SimpleNamespace(create=create))
        recu = []
        with patch("core.cloud.enregistrer_usage"):
            rep = p.repondre_flux("s", [{"role": "user", "content": "Ecran ?"}], [], recu.append)
        self.assertTrue(appels["stream"])
        self.assertEqual(recu, ["Je ", "regarde."])
        self.assertEqual(rep.stop_reason, "tool_use")
        self.assertEqual(rep.content[-1].name, "capture_screen")

    def test_openai_stream_sans_fin_leve(self):
        p = OpenAIProvider.__new__(OpenAIProvider)
        p.modele, p.qualite = "gpt-test", False
        p.client = SimpleNamespace(responses=SimpleNamespace(create=lambda **k: iter([])))
        with self.assertRaises(RuntimeError):
            p.repondre_flux("s", [{"role": "user", "content": "x"}], [], lambda f: None)

    def test_claude_stream_relaie_le_texte(self):
        final = SimpleNamespace(stop_reason="end_turn", content=[], usage=None)

        class Flux:
            text_stream = iter(["Bon", "jour."])

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def get_final_message(self):
                return final

        p = ClaudeProvider.__new__(ClaudeProvider)
        p.modele = "claude-test"
        p.client = SimpleNamespace(messages=SimpleNamespace(stream=lambda **k: Flux()))
        recu = []
        self.assertIs(p.repondre_flux("s", [], [], recu.append), final)
        self.assertEqual(recu, ["Bon", "jour."])

    def _ollama(self):
        p = OllamaProvider.__new__(OllamaProvider)
        p.hote, p.modele, p.garder_charge = "http://localhost:11434", "qwen-test", "30m"
        return p

    def test_ollama_stream_assemble_texte_et_appels(self):
        lignes = [json.dumps({"message": {"content": "Je "}}).encode(),
                  json.dumps({"message": {"content": "lance.", "tool_calls": [
                      {"function": {"name": "lire_musique", "arguments": {"titre": "x"}}}]}}).encode(),
                  json.dumps({"done": True}).encode()]

        class R:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def raise_for_status(self):
                pass

            def iter_lines(self):
                return iter(lignes)

        recu = []
        faux = SimpleNamespace(post=lambda *a, **k: R())
        with patch.dict(sys.modules, {"requests": faux}):
            rep = self._ollama().repondre_flux("s", [{"role": "user", "content": "x"}], [],
                                               recu.append)
        self.assertEqual(recu, ["Je ", "lance."])
        self.assertEqual(rep.stop_reason, "tool_use")
        self.assertEqual(rep.content[1].input, {"titre": "x"})

    def test_ollama_echec_avant_tout_texte_replie_sur_l_appel_complet(self):
        p = self._ollama()
        complet = Reponse("end", [Bloc("text", text="Repli.")])
        recu = []

        def coupe(*a, **k):
            raise OSError("coupe")

        with patch.dict(sys.modules, {"requests": SimpleNamespace(post=coupe)}), \
                patch.object(OllamaProvider, "repondre", return_value=complet) as repondre:
            rep = p.repondre_flux("s", [{"role": "user", "content": "x"}], [], recu.append)
        repondre.assert_called_once()
        self.assertIs(rep, complet)
        self.assertEqual(recu, ["Repli."])


class PrechauffageTests(unittest.TestCase):
    def _ollama(self, post):
        p = OllamaProvider.__new__(OllamaProvider)
        p.hote, p.modele, p.garder_charge = "http://localhost:11434", "qwen-test", "30m"
        return p, patch.dict(sys.modules, {"requests": SimpleNamespace(post=post)})

    def test_prechauffage_charge_le_modele_avec_le_prompt_systeme(self):
        envoye = {}

        def post(url, json=None, **k):
            envoye.update(json)
            return SimpleNamespace(raise_for_status=lambda: None)

        p, faux = self._ollama(post)
        with faux:
            p.prechauffer("Tu es Jarvis.")
        self.assertEqual(envoye["messages"][0], {"role": "system", "content": "Tu es Jarvis."})
        self.assertEqual(envoye["keep_alive"], "30m")
        self.assertEqual(envoye["options"]["num_predict"], 1)

    def test_le_flux_garde_le_modele_charge(self):
        envoye = {}

        class R:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def raise_for_status(self):
                pass

            def iter_lines(self):
                return iter([json.dumps({"message": {"content": "Ok."}, "done": True}).encode()])

        def post(url, json=None, **k):
            envoye.update(json)
            return R()

        p, faux = self._ollama(post)
        with faux:
            p.repondre_flux("s", [{"role": "user", "content": "x"}], [], lambda f: None)
        self.assertEqual(envoye["keep_alive"], "30m")

    def test_cloud_sans_prechauffage(self):
        self.assertIsNone(ProviderLLM().prechauffer("s"))

    def test_localhost_remplace_par_ipv4(self):
        from core.config import adresse_locale
        self.assertEqual(adresse_locale("http://localhost:11434/"), "http://127.0.0.1:11434")
        self.assertEqual(adresse_locale("http://LOCALHOST"), "http://127.0.0.1")
        self.assertEqual(adresse_locale("http://localhost.example.com:1"),
                         "http://localhost.example.com:1")
        self.assertEqual(adresse_locale("http://192.168.1.20:11434"), "http://192.168.1.20:11434")
        with patch("core.llm.reglage", lambda c, d=None: "http://localhost:11434"
                   if c == "ollama.hote" else d):
            self.assertEqual(OllamaProvider().hote, "http://127.0.0.1:11434")


class RepondreJarvisFluxTests(unittest.TestCase):
    """La boucle de dialogue ne repete pas une reponse deja dite en flux."""

    def _repondre(self, texte_modele):
        import jarvis

        class Modele(ProviderLLM):
            nom = "Test"

            def repondre(self, systeme, historique, outils):
                return Reponse("end", [Bloc("text", text=texte_modele)])

        dits, joues = [], []
        historique = [{"role": "user", "content": "Raconte-moi quelque chose."}]
        reglage = lambda c, d=None: True if c == "assistant.parole_en_flux" else d  # noqa: E731
        with patch("core.llm.llm", return_value=Modele()), \
                patch.object(jarvis, "_repondre_route_prioritaire_commune", return_value=None), \
                patch.object(jarvis, "_hud"), \
                patch.object(jarvis, "_preparer_parole", return_value=None), \
                patch.object(jarvis, "_jouer_parole",
                             side_effect=lambda t, a, i=True: joues.append(t)), \
                patch.object(jarvis, "dire", side_effect=dits.append), \
                patch.object(jarvis.config, "reglage", side_effect=reglage):
            jarvis._INTERRUPTION.clear()
            texte = jarvis.repondre(historique)
        return texte, joues, dits

    def test_reponse_vide_relancee_une_fois(self):
        import jarvis
        reponses = iter(["", "Les moteurs sont des 2306."])

        class Modele(ProviderLLM):
            nom = "Test"

            def repondre(self, systeme, historique, outils):
                return Reponse("end", [Bloc("text", text=next(reponses))])

        joues = []
        reglage = lambda c, d=None: True if c == "assistant.parole_en_flux" else d  # noqa: E731
        with patch("core.llm.llm", return_value=Modele()), \
                patch.object(jarvis, "_repondre_route_prioritaire_commune", return_value=None), \
                patch.object(jarvis, "_hud"), \
                patch.object(jarvis, "_preparer_parole", return_value=None), \
                patch.object(jarvis, "_jouer_parole",
                             side_effect=lambda t, a, i=True: joues.append(t)), \
                patch.object(jarvis, "dire"), \
                patch.object(jarvis.config, "reglage", side_effect=reglage):
            jarvis._INTERRUPTION.clear()
            texte = jarvis.repondre([{"role": "user", "content": "Et les moteurs ?"}])
        self.assertEqual(texte, "Les moteurs sont des 2306.")
        self.assertEqual(joues, ["Les moteurs sont des 2306."])

    def test_reponse_dite_une_seule_fois(self):
        texte, joues, dits = self._repondre("Il fait beau. Profite bien.")
        self.assertEqual(joues, ["Il fait beau.", "Profite bien."])
        self.assertEqual(dits, [])
        self.assertEqual(texte, "Il fait beau. Profite bien.")

    def test_reponse_affichee_au_hud_une_seule_fois(self):
        import jarvis
        with patch.object(jarvis, "_hud") as hud:
            jarvis._afficher_reponse_tot("Il fait beau.")
            jarvis._dire_jarvis_hud("Il fait beau.")
            jarvis._dire_jarvis_hud("Autre reponse.")
        affiches = [c.args[1] for c in hud.call_args_list if c.args[0] == "dire_jarvis"]
        self.assertEqual(affiches, ["Il fait beau.", "Autre reponse."])

    def test_fausse_action_remplacee_par_l_aveu(self):
        texte, joues, dits = self._repondre("Bien sur. C'est fait.")
        self.assertEqual(joues, ["Bien sur."])
        self.assertEqual(dits, [honnetete.AUCUNE_ACTION])
        self.assertEqual(texte, honnetete.AUCUNE_ACTION)


if __name__ == "__main__":
    unittest.main()
