"""Modules optionnels : un module personnel inactif disparait du LLM, du MCP et de l'execution."""

import unittest
from unittest import mock

from core import modules, registre

registre.charger_outils()


def _config(actifs):
    return mock.patch("core.modules.reglage",
                      lambda chemin, defaut=None: actifs if chemin == "modules.actifs" else defaut)


class ModulesTests(unittest.TestCase):
    def test_coeur_toujours_actif(self):
        with _config([]):
            for module in ("cad", "agenda", "mail", "memoire", "ecran"):
                self.assertTrue(modules.actif(module), module)

    def test_groupes_desactives_par_defaut(self):
        with _config([]):
            for module in ("instagram", "loopstr", "obs", "discord_bot", "finances", "colis"):
                self.assertFalse(modules.actif(module), module)

    def test_activation_par_groupe(self):
        with _config(["contenu"]):
            self.assertTrue(modules.actif("obs"))
            self.assertFalse(modules.actif("finances"))
        with _config("admin"):
            self.assertTrue(modules.actif("colis"))

    def test_schemas_sans_module_inactif(self):
        with _config([]):
            noms = {s["name"] for s in registre.schemas_api()}
        self.assertNotIn("instagram_resume", noms)
        self.assertNotIn("suivi_colis", noms)
        self.assertIn("concevoir_piece", noms)
        with _config(["contenu", "admin"]):
            noms = {s["name"] for s in registre.schemas_api()}
        self.assertIn("instagram_resume", noms)
        self.assertIn("suivi_colis", noms)

    def test_execution_refusee_si_inactif(self):
        outil = registre.get("factures_statut")
        with _config([]), mock.patch.object(outil, "fonction") as fonction:
            resultat = registre.executer(outil, {})
        fonction.assert_not_called()
        self.assertIn("desactive", resultat)

    def test_mcp_sans_module_inactif(self):
        with _config([]):
            self.assertFalse([o for o in registre.exposes_mcp()
                              if modules.groupe(o.module)])

    def test_routeur_colis_ignore_si_inactif(self):
        from core.routage_intentions import decider_prioritaire
        with _config([]):
            decision = decider_prioritaire("Où en sont mes colis ?")
        self.assertFalse(decision and decision.outil == "suivi_colis")


if __name__ == "__main__":
    unittest.main()
