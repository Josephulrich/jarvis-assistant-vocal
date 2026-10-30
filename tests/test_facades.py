"""Facades (« maison », « listes »…) : moins d'outils pour le modele, aucune regle affaiblie."""

import unittest
from unittest import mock

from core import registre

registre.charger_outils()


def _noms(schemas):
    return {s["name"] for s in schemas}


class FacadesTests(unittest.TestCase):
    def test_chaque_operation_pointe_vers_un_vrai_outil(self):
        for nom, (_, operations) in registre.facades().items():
            for operation, reel in operations.items():
                with self.subTest(facade=nom, operation=operation):
                    self.assertIsNotNone(registre.get(reel), reel)

    def test_le_catalogue_principal_est_nettement_plus_court(self):
        detaille = registre.schemas_api()
        regroupe = registre.schemas_api(avec_facades=True)
        self.assertLessEqual(len(regroupe), len(detaille) - 40)
        self.assertTrue({"maison", "media", "listes", "applications", "focus"} <= _noms(regroupe))
        self.assertNotIn("allumer_lumiere", _noms(regroupe))
        self.assertIn("concevoir_piece", _noms(regroupe))          # hors facade : inchange

    def test_sans_facades_par_defaut(self):
        # Satellites, pont iPhone, MCP : outils detailles et regles par nom intactes.
        noms = _noms(registre.schemas_api())
        self.assertIn("allumer_lumiere", noms)
        self.assertNotIn("maison", noms)
        self.assertFalse(any(o.nom in registre.facades() for o in registre.exposes_mcp()))

    def test_facade_limitee_au_domaine_de_la_demande(self):
        schemas = registre.schemas_api(modules={"lumieres"}, avec_facades=True)
        self.assertEqual(_noms(schemas), {"maison"})
        operations = schemas[0]["input_schema"]["properties"][registre.DISCRIMINANT]["enum"]
        self.assertEqual(set(operations), {"lumiere", "luminosite", "couleur"})

    def test_mode_local_retire_les_operations_non_locales(self):
        schema = next(s for s in registre.schemas_api(local_seulement=True, avec_facades=True)
                      if s["name"] == "media")
        operations = schema["input_schema"]["properties"][registre.DISCRIMINANT]["enum"]
        self.assertNotIn("netflix", operations)

    def test_resolution_vers_l_outil_reel_et_ses_seuls_arguments(self):
        nom, args = registre.resoudre_facade(
            "maison", {"operation": "lumiere", "piece": "salon", "allumer": True, "intrus": 1})
        self.assertEqual(nom, "allumer_lumiere")
        self.assertEqual(args, {"piece": "salon", "allumer": True})

    def test_operation_inconnue(self):
        nom, message = registre.resoudre_facade("maison", {"operation": "decoller"})
        self.assertIsNone(nom)
        self.assertIn("Possibles", message)

    def test_un_outil_ordinaire_passe_tel_quel(self):
        self.assertEqual(registre.resoudre_facade("meteo", {"ville": "Lyon"}),
                         ("meteo", {"ville": "Lyon"}))


class SecuriteFacadesTests(unittest.TestCase):
    """La facade ne decide de rien : l'outil reel garde sa confirmation et son niveau."""

    def _executer(self, facade, args):
        import jarvis
        bloc = mock.Mock(type="tool_use", id="t1", name=None, input=args)
        bloc.name = facade
        registre.annuler_confirme()
        with mock.patch.object(jarvis, "_hud"), mock.patch.object(registre, "executer") as executer:
            resultats = jarvis._executer_outils([bloc])
        return resultats, executer

    def test_vider_une_liste_exige_toujours_une_confirmation(self):
        _, executer = self._executer("listes", {"operation": "vider", "liste": "courses"})
        executer.assert_not_called()
        self.assertEqual(registre.nom_en_attente(), "vider_liste")
        registre.annuler_confirme()

    def test_ajouter_une_application_reste_n3(self):
        _, executer = self._executer(
            "applications", {"operation": "ajouter", "nom": "jeu", "chemin": "C:\\jeu.exe"})
        executer.assert_not_called()
        self.assertEqual(registre.nom_en_attente(), "ajouter_app")
        self.assertEqual(registre.niveau(registre.nom_en_attente()), "N3")
        registre.annuler_confirme()

    def test_action_sure_executee_sous_son_vrai_nom(self):
        resultats, executer = self._executer("listes", {"operation": "afficher"})
        executer.assert_called_once()
        self.assertEqual(executer.call_args.args[0].nom, "afficher_taches")
        self.assertEqual(resultats[0]["tool_use_id"], "t1")


if __name__ == "__main__":
    unittest.main()
