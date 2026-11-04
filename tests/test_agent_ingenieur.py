"""Agent ingenieur : un grand modele pilote les outils d'un serveur MCP jusqu'au livrable ;
le schema passe par KiCad quand il est disponible, l'ancienne voie restant le secours."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import agent_ingenieur as agent
from core.mcp_client import ServeurMCP

ROOT = Path(__file__).resolve().parents[1]


class FauxServeur:
    def __init__(self, reponses):
        self.reponses, self.appels = reponses, []

    def outils(self, noms=None):
        return [{"type": "function", "function": {"name": "compile_schematic", "parameters": {}}}]

    def appeler(self, nom, arguments=None):
        self.appels.append((nom, arguments))
        r = self.reponses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def appel(nom, **arguments):
    return {"tool_calls": [{"function": {"name": nom, "arguments": arguments}}]}


class AgentTest(unittest.TestCase):
    def test_enchaine_les_outils_et_rend_les_erreurs_au_modele(self):
        serveur = FauxServeur([RuntimeError("pin 'TRIG' inconnue"), "OK : sortie.svg"])
        vus = []

        def chat(messages, outils, nom_modele=None):
            vus.append(messages[-1])
            return ([appel("compile_schematic", design={}), appel("compile_schematic", design={"v": 2}),
                     {"content": "Schema 555 produit."}])[len(vus) - 1]

        with mock.patch.object(agent, "_chat", side_effect=chat):
            r = agent.resoudre("un 555", serveur)
        self.assertTrue(r["ok"])
        self.assertEqual(r["texte"], "Schema 555 produit.")
        self.assertIn("ERREUR de l'outil", vus[1]["content"])     # l'erreur revient au modele
        self.assertEqual(len(serveur.appels), 2)

    def test_modele_indisponible_le_dit(self):
        with mock.patch.object(agent, "_chat", side_effect=RuntimeError("unauthorized")):
            r = agent.resoudre("un 555", FauxServeur([]))
        self.assertFalse(r["ok"])
        self.assertIn("ne repond pas", r["texte"])


class ClientMcpTest(unittest.TestCase):
    def test_parle_au_serveur_mcp_de_jarvis(self):
        serveur = ServeurMCP("jarvis", sys.executable, ["-m", "jarvis_mcp.mcp_server"], str(ROOT))
        try:
            noms = [o["function"]["name"] for o in serveur.outils()]
            self.assertIn("calculer", noms)
            self.assertIn("8,696 A", serveur.appeler("calculer", {"expression": "2000 W / 230 V"}))
        finally:
            serveur.arreter()


class SchemaKicadTest(unittest.TestCase):
    def test_svg_lu_dans_le_resultat_et_copie_pour_le_hud(self):
        from tools import schema_electronique as se
        with tempfile.TemporaryDirectory() as d:
            svg = Path(d) / "ne555.svg"
            svg.write_text("<svg/>", encoding="utf-8")
            journal = [("export_schematic_image", {}, f"Image exportee : {svg}")]
            self.assertEqual(se._svg_produit(journal), svg)
            with mock.patch("core.agent_ingenieur.resoudre",
                            return_value={"ok": True, "texte": "**NE555** astable, 1 Hz.", "journal": journal}), \
                    mock.patch("core.mcp_client.serveur"), \
                    mock.patch.object(se, "dossier_sortie", return_value=Path(d) / "sortie"), \
                    mock.patch.object(se, "_par_hud", return_value=False), \
                    mock.patch.object(se, "_afficher"):
                phrase = se._produire_kicad("un 555", "un 555 astable")
            self.assertTrue(any((Path(d) / "sortie").glob("*.svg")))
        self.assertTrue(phrase.startswith("Schema concu dans KiCad"))
        self.assertNotIn("**", phrase)

    def test_sans_kicad_la_voie_de_secours_prend_le_relais(self):
        from tools import schema_electronique as se
        with mock.patch.object(se, "_kicad_possible", return_value=False), \
                mock.patch.object(se, "_produire_kicad") as kicad, \
                mock.patch.object(se, "boucle_generation", return_value=(False, "", Path(tempfile.gettempdir()) / "x", "erreur")), \
                mock.patch.object(se, "_par_hud", return_value=False):
            se._produire("un 555", "un 555")
        kicad.assert_not_called()


if __name__ == "__main__":
    unittest.main()


class CerveauCloudTest(unittest.TestCase):
    def test_repli_local_si_le_cloud_ne_repond_pas(self):
        from core import llm
        reglages = {"ollama.cerveau_cloud": True, "ollama.modele": "qwen3.5:4b",
                    "ollama.modele_cloud": "gpt-oss:120b-cloud"}
        with mock.patch.object(llm, "reglage", side_effect=lambda cle, defaut=None: reglages.get(cle, defaut)):
            fournisseur = llm.OllamaProvider()
        modeles = []

        def chat(messages, tools, nudge=None):
            modeles.append(fournisseur._modele_actif())
            if fournisseur._modele_actif().endswith("-cloud"):
                raise RuntimeError("quota")
            return {"message": {"content": "ok"}}

        with mock.patch.object(fournisseur, "_chat_modele", side_effect=chat):
            self.assertEqual(fournisseur._chat([], []), {"message": {"content": "ok"}})
            fournisseur._chat([], [])                   # reste en local pendant la pause
        self.assertEqual(modeles, ["gpt-oss:120b-cloud", "qwen3.5:4b", "qwen3.5:4b"])
