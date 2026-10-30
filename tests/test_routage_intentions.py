"""Tests du routeur partagé et du catalogue d'outils réduit."""

import unittest

from unittest.mock import patch



from core import registre

from core.routage_intentions import (decider_prioritaire,

                                     est_demande_vision_ecran,

                                     modules_pour_phrase)





class SelectionDomainesTests(unittest.TestCase):

    def test_conversation_simple_n_expose_aucun_outil(self):

        self.assertEqual(modules_pour_phrase("Comment ça va aujourd'hui ?"), set())



    def test_vision_ecran_reste_separee_du_domaine_web(self):

        modules = modules_pour_phrase("Lis cette erreur sur mon écran")

        self.assertIn("ecran", modules)

        self.assertIn("astra_pc", modules)

        self.assertNotIn("navigateur", modules)



    def test_lecture_ecran_prend_la_route_vision_pas_astra(self):

        self.assertTrue(est_demande_vision_ecran("Lis cette erreur sur mon écran"))

        decision = decider_prioritaire("Lis cette erreur sur mon écran")

        self.assertEqual(decision.type, "vision")

        self.assertFalse(est_demande_vision_ecran("Clique sur ce bouton à l'écran"))

        phrase_vocale = "Jarvis, qu'est-ce qu'il y a sur mon écran ?"
        self.assertTrue(est_demande_vision_ecran(phrase_vocale))
        decision_vocale = decider_prioritaire(phrase_vocale)
        self.assertIsNotNone(decision_vocale)
        self.assertEqual(decision_vocale.type, "vision")



    def test_plusieurs_domaines_peuvent_etre_combines(self):

        modules = modules_pour_phrase(

            "Regarde mon agenda puis lis mes mails et donne-moi la météo")

        self.assertTrue({"agenda", "mail", "meteo"}.issubset(modules))



    def test_lumiere_et_mode_visio_exposent_les_deux_outils(self):

        modules = modules_pour_phrase(

            "Allume la lumière du bureau et lance le mode visio")

        self.assertIn("amaran", modules)

        self.assertIn("gestes", modules)



    def test_action_inconnue_conserve_le_catalogue_complet(self):

        self.assertIsNone(modules_pour_phrase("Modifie ce réglage mystérieux"))

        self.assertIsNone(modules_pour_phrase("Affiche quelque chose de spécial"))



    def test_mode_et_sortie_audio_ont_leurs_outils(self):

        self.assertTrue({"budget", "modes"}.issubset(

            modules_pour_phrase("Passe en mode qualité")))

        self.assertIn("systeme", modules_pour_phrase("Change la sortie audio"))



    def test_nouveaux_domaines_etude_concentration_et_temps(self):

        self.assertIn("mode_focus", modules_pour_phrase("45 minutes de concentration"))

        self.assertIn("time_tracker", modules_pour_phrase("Je bosse pour le client Acme"))

        self.assertIn("etude", modules_pour_phrase("Interroge-moi sur ce cours"))

        self.assertIn("mail", modules_pour_phrase("Fais le tri de mes mails"))



    def test_triage_et_lecture_mail_sont_routes_sans_decision_du_llm(self):

        for phrase, outil, arguments in (

                ("Trie mes mails", "trier_mails", {}),

                ("Fais le tri de mes mails", "trier_mails", {}),

                ("Trié mes mails", "trier_mails", {}),

                ("Lis mes mails", "lire_mails", {"nombre": 10}),

                ("Fais-moi un récap de mes mails d'aujourd'hui",

                 "recap_mails_jour", {}),

                ("Tu peux m'expliquer ce qu'il y a dans ma messagerie ?",

                 "trier_mails", {}),

                ("Parle-moi des derniers courriels dans ma messagerie",

                 "trier_mails", {}),

                ("Tu peux jeter un œil à ma boîte mail ?",

                 "trier_mails", {}),

                ("Fais-moi le point sur les courriels reçus aujourd'hui",

                 "recap_mails_jour", {}),

                ("Peux-tu afficher ma boîte mail ?", "lire_mails", {"nombre": 10})):

            with self.subTest(phrase=phrase):

                decision = decider_prioritaire(phrase)

                self.assertEqual(

                    (decision.type, decision.outil, decision.arguments),

                    ("outil", outil, arguments),

                )



        self.assertIsNone(decider_prioritaire("Ne trie pas mes mails"))



    def test_formulations_naturelles_consultent_l_agenda(self):

        for phrase in (

                "Qu'est-ce que j'ai de prévu dans mon calendrier demain ?",

                "Raconte-moi les événements de la semaine prochaine",

                "As-tu quelque chose dans mon agenda ce week-end ?",

                "Jette un œil à mon agenda demain"):

            with self.subTest(phrase=phrase):

                decision = decider_prioritaire(phrase)

                self.assertEqual((decision.type, decision.outil),

                                 ("outil", "get_events"))

                self.assertEqual(decision.arguments["periode"], phrase)



    def test_programmer_une_reunion_expose_l_agenda_sans_router_vers_une_lecture(self):

        phrase = "Programme une réunion de projet demain à 10h"



        self.assertIsNone(decider_prioritaire(phrase))

        self.assertIn("agenda", modules_pour_phrase(phrase))

        schemas = registre.schemas_api(local_seulement=True, modules={"agenda"})

        self.assertIn("create_event", {schema["name"] for schema in schemas})



    def test_questions_d_actualite_exposent_la_recherche_web(self):

        self.assertIn("web", modules_pour_phrase("Qui est le Ballon d'Or 2026 ?"))

        self.assertIn("web", modules_pour_phrase("Ça a eu lieu hier !"))



    def test_demande_sans_verbe_connu_garde_tous_les_outils(self):

        # Cas reel : « je veux suivre... » partait sans aucun outil et le modele improvisait.

        self.assertIsNone(modules_pour_phrase("Je veux que tu t'occupes de mon truc"))

        self.assertIsNone(modules_pour_phrase("Tu peux regarder ça pour moi ?"))

        self.assertEqual(modules_pour_phrase("Je suis fatiguée ce soir"), set())



    def test_colis_routes_directement_vers_le_suivi(self):

        for phrase in ("Je veux suivre juste mes colis, tout mes colis.",

                       "Où en sont mes colis ?", "Ma commande arrive quand ?",

                       "J'ai des livraisons aujourd'hui ? mes livraisons"):

            with self.subTest(phrase=phrase):

                decision = decider_prioritaire(phrase)

                self.assertEqual((decision.type, decision.outil), ("outil", "suivi_colis"))

        for phrase in ("Envoie un colis à ma mère", "Allume la lumière du bureau"):

            with self.subTest(phrase=phrase):

                decision = decider_prioritaire(phrase)

                self.assertFalse(decision and decision.outil == "suivi_colis")

        self.assertIn("colis", modules_pour_phrase("Un paquet doit arriver ?"))



    def test_question_de_fond_expose_hermes_et_le_web(self):

        modules = modules_pour_phrase("Fais une recherche de fond et compare ces micros")

        self.assertTrue({"deleguer_a_hermes", "web"}.issubset(modules))



    def test_comprehension_naturelle_generale(self):

        cas = [

            ("tu pourrais me lancer la calculatrice", "ouvrir_application"),

            ("est-ce que tu peux m'ouvrir discord s'il te plaît", "ouvrir_application"),

            ("peux-tu m'ajouter du pain sur ma liste de courses", "ajouter_tache"),

            ("tu pourrais me chercher ma datasheet STM32", "chercher_fichier"),

            ("je voudrais que tu notes que j'ai fini le rapport", "noter"),

            ("je veux écouter des opening de city hunter", "lire_musique"),

            ("j'aimerais écouter du daft punk", "lire_musique"),

            ("tu pourrais me mettre l'opening 1 de naruto", "lire_musique"),

            ("peux-tu me générer une image d'un chat astronaute", "generer_image"),

            ("je veux chercher sur le web les actualités", "chercher_web"),

        ]

        for phrase, outil_attendu in cas:

            with self.subTest(phrase=phrase):

                d = decider_prioritaire(phrase)

                self.assertIsNotNone(d, f"Echec de routage pour '{phrase}'")

                self.assertEqual(d.outil, outil_attendu)





class RegistreFiltreTests(unittest.TestCase):

    def test_capture_screen_est_bien_la_fonction_enregistree(self):

        from tools import ecran

        self.assertIs(registre.get("capture_screen").fonction,

                      ecran.capture_screen)



    def test_schemas_api_filtre_par_module(self):

        def lire_mail_test():

            return "mail"



        def heure_test():

            return "heure"



        lire_mail_test.__module__ = "tools.mail"

        heure_test.__module__ = "tools.temps"



        with patch.dict(registre._REGISTRE, {}, clear=True):

            registre.outil("mail_test", "test mail")(lire_mail_test)

            registre.outil("heure_test", "test heure")(heure_test)

            noms = {s["name"] for s in registre.schemas_api(modules={"mail"})}

            self.assertEqual(noms, {"mail_test"})

            self.assertEqual(registre.schemas_api(modules=set()), [])





if __name__ == "__main__":

    unittest.main()
