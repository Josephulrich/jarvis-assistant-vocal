import json
import unittest
from unittest.mock import patch

from core import ollama_local


class ReponseHTTP:
    def __init__(self, resultat):
        self.resultat = resultat

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self.resultat).encode("utf-8")


class OllamaLocalTest(unittest.TestCase):
    def test_envoie_une_requete_au_modele_local(self):
        reponse = ReponseHTTP({"message": {"content": "Résumé local."}})
        with patch.object(ollama_local, "reglage", side_effect=lambda cle, defaut=None: {
                "ollama.hote": "http://127.0.0.1:11434/",
                "ollama.modele": "qwen3.5:4b",
        }.get(cle, defaut)), patch.object(
                ollama_local, "urlopen", return_value=reponse) as ouvrir:
            resultat = ollama_local.discuter(
                "Consigne", "Texte privé", format_json=True, contexte=50000)

        self.assertEqual(resultat, "Résumé local.")
        requete = ouvrir.call_args.args[0]
        donnees = json.loads(requete.data)
        self.assertEqual(requete.full_url, "http://127.0.0.1:11434/api/chat")
        self.assertEqual(ouvrir.call_args.kwargs["timeout"], 120)
        self.assertEqual(donnees["format"], "json")
        self.assertEqual(donnees["options"]["num_ctx"], 32768)
        self.assertIn("Texte privé", donnees["messages"][1]["content"])

    def test_refuse_un_hote_non_local_sans_envoi(self):
        with patch.object(ollama_local, "reglage", side_effect=lambda cle, defaut=None: {
                "ollama.hote": "https://localhost:11434",
                "ollama.modele": "qwen3.5:4b",
        }.get(cle, defaut)), patch.object(ollama_local, "urlopen") as ouvrir:
            with self.assertRaisesRegex(ValueError, "localhost"):
                ollama_local.discuter("Consigne", "Texte privé")
        ouvrir.assert_not_called()


if __name__ == "__main__":
    unittest.main()
