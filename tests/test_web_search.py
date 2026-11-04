import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from tools import web


class RechercheWebTest(unittest.TestCase):
    def test_retourne_titres_urls_dates_et_extraits_des_sources(self):
        class FakeDDGS:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def text(self, requete, **kwargs):
                self.requete = requete
                self.options = kwargs
                return [{
                    "title": "Résultat récent",
                    "href": "https://example.test/article",
                    "date": "2026-10-26",
                    "body": "La cérémonie s’est déroulée hier.",
                }]

        with patch.dict(sys.modules, {"ddgs": SimpleNamespace(DDGS=FakeDDGS)}),                 patch("core.anonymat.actif", return_value=False):
            resultat = web.chercher_web("Ballon d'Or 2026")

        self.assertIn("Résultat récent", resultat)
        self.assertIn("2026-10-26", resultat)
        self.assertIn("https://example.test/article", resultat)
        self.assertIn("La cérémonie s’est déroulée hier.", resultat)


if __name__ == "__main__":
    unittest.main()
