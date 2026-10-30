import datetime
import io
import json
import queue
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import hud
import jarvis
from tools import agenda


class HudChatTest(unittest.TestCase):
    def setUp(self):
        self.commandes = hud._COMMANDES
        hud._COMMANDES = queue.Queue(maxsize=20)
        jarvis.registre.annuler_confirme()

    def tearDown(self):
        jarvis.registre.annuler_confirme()
        hud._COMMANDES = self.commandes

    def test_commande_du_hud_est_mise_en_file_et_retiree(self):
        hud._ajouter_commande("  Résume ce texte  ")
        self.assertEqual(hud.recevoir_commande(), "Résume ce texte")
        self.assertIsNone(hud.recevoir_commande())

    def test_refuse_message_vide_trop_long_ou_file_pleine(self):
        for texte in (" ", "x" * 32001):
            with self.subTest(taille=len(texte)), self.assertRaises(ValueError):
                hud._ajouter_commande(texte)
        for _ in range(20):
            hud._ajouter_commande("question")
        with self.assertRaisesRegex(RuntimeError, "trop de demandes"):
            hud._ajouter_commande("en attente")

    def test_document_est_extrait_sans_conserver_le_fichier_temporaire(self):
        temporaire = {}

        def extraire(chemin):
            temporaire["chemin"] = Path(chemin)
            return "Texte du document", 1

        with patch("core.fichiers_locaux._extraire_texte", side_effect=extraire):
            texte, tronque, avertissement = hud._extraire_document_depose(
                "cours, d'été.txt", b"contenu")

        self.assertEqual(texte, "Texte du document")
        self.assertFalse(tronque)
        self.assertEqual(avertissement, "")
        self.assertFalse(temporaire["chemin"].exists())

    def test_limite_document_est_de_100_mo(self):
        self.assertEqual(hud.LIMITE_DOCUMENT_OCTETS, 100 * 1024 * 1024)

    def test_ocr_est_utilise_pour_les_images(self):
        image = b"contenu-image"
        with patch("core.fichiers_locaux._extraire_texte",
                   return_value=("Texte OCR de l’image", 0)) as extraire:
            texte, tronque, avertissement = hud._extraire_document_depose(
                "photo d'été.png", image)

        self.assertEqual((texte, tronque), ("Texte OCR de l’image", False))
        self.assertEqual(avertissement, "")
        self.assertEqual(extraire.call_args.args[0].suffix, ".png")

    def test_signale_un_document_tronque(self):
        contenu = "a" * 22000
        with patch("core.fichiers_locaux._extraire_texte",
                   return_value=(contenu, 3)):
            texte, tronque, _ = hud._extraire_document_depose("rapport.pdf", b"%PDF-...")

        self.assertEqual(len(texte), 21000)
        self.assertTrue(tronque)

    def test_signale_une_ocr_partielle_ou_peu_fiable(self):
        from core import fichiers_locaux
        from core.ocr import Resultat

        def extraire(_):
            fichiers_locaux.DERNIERE_OCR["resultat"] = Resultat(
                "Texte extrait", 5, 6, 48, 3)
            return "Texte extrait", 5

        with patch("core.fichiers_locaux._extraire_texte", side_effect=extraire):
            _, tronque, avertissement = hud._extraire_document_depose(
                "scan.pdf", b"%PDF-...")

        self.assertTrue(tronque)
        self.assertIn("3 page(s) lue(s) sur 5", avertissement)
        self.assertIn("Qualité OCR faible", avertissement)

    def test_refuse_seulement_les_chemins_et_formats_non_lisibles(self):
        for nom in ("../secret.txt", "script.py", "cours.pdf/other",
                    "photo.svg", "document.odt"):
            with self.subTest(nom=nom), self.assertRaises(ValueError):
                hud._extraire_document_depose(nom, b"contenu")

    def test_api_message_place_le_texte_dans_la_file_de_jarvis(self):
        corps = b'{"message":"Bonjour Jarvis"}'
        reponses = []
        requete = SimpleNamespace(
            path="/api/message",
            headers={"Content-Length": str(len(corps)),
                     "Content-Type": "application/json",
                     "X-Jarvis-HUD": "1"},
            rfile=io.BytesIO(corps),
            _locale=lambda: True,
            _json=lambda donnees, statut=200: reponses.append((donnees, statut)),
        )

        hud._Poignee.do_POST(requete)

        self.assertEqual(hud.recevoir_commande(), "Bonjour Jarvis")
        self.assertEqual(reponses[0][1], 202)

    def test_api_message_separe_question_visible_du_contexte_document(self):
        contexte = "Question de l’utilisateur :\nQue contient ce PDF ?\n[extrait long]"
        affichage = "Que contient ce PDF ?\n📎 cours.pdf"
        corps = json.dumps(
            {"message": contexte, "affichage": affichage},
            ensure_ascii=False,
        ).encode("utf-8")
        reponses = []
        requete = SimpleNamespace(
            path="/api/message",
            headers={"Content-Length": str(len(corps)),
                     "Content-Type": "application/json",
                     "X-Jarvis-HUD": "1"},
            rfile=io.BytesIO(corps),
            _locale=lambda: True,
            _json=lambda donnees, statut=200: reponses.append((donnees, statut)),
        )

        hud._Poignee.do_POST(requete)

        commande = hud.recevoir_commande()
        self.assertEqual(commande, hud.CommandeHUD(contexte, affichage))
        self.assertEqual(reponses[0][1], 202)

    def test_api_document_extrait_et_renvoie_le_texte_local(self):
        corps = b"contenu"
        reponses = []
        requete = SimpleNamespace(
            path="/api/document?nom=cours.txt",
            headers={"Content-Length": str(len(corps)),
                     "Content-Type": "application/octet-stream",
                     "X-Jarvis-HUD": "1"},
            rfile=io.BytesIO(corps),
            _locale=lambda: True,
            _json=lambda donnees, statut=200: reponses.append((donnees, statut)),
        )
        with patch.object(hud, "_extraire_document_depose",
                          return_value=("Texte extrait", False, "")) as extraire:
            hud._Poignee.do_POST(requete)

        extraire.assert_called_once_with("cours.txt", corps)
        self.assertEqual(reponses[0][0]["texte"], "Texte extrait")
        self.assertFalse(reponses[0][0]["tronque"])

    def test_api_document_refuse_au_dela_de_100_mo(self):
        reponses = []
        requete = SimpleNamespace(
            path="/api/document?nom=cours.txt",
            headers={"Content-Length": str(hud.LIMITE_DOCUMENT_OCTETS + 1),
                     "Content-Type": "application/octet-stream",
                     "X-Jarvis-HUD": "1"},
            rfile=io.BytesIO(),
            _locale=lambda: True,
            _json=lambda donnees, statut=200: reponses.append((donnees, statut)),
        )

        hud._Poignee.do_POST(requete)

        self.assertEqual(reponses[0][1], 413)
        self.assertEqual(reponses[0][0]["message"],
                         "Le fichier dépasse la limite de 100 Mo.")

    def test_chat_texte_affiche_la_reponse_sans_la_prononcer(self):
        historique = []
        flux, reveil, whisper = object(), object(), object()
        def repondre_mock(*args, **kwargs):
            historique.append({"role": "assistant", "content": "Réponse texte"})
            return "Réponse texte", False, False

        with patch.object(jarvis, "repondre_en_ecoutant",
                          side_effect=repondre_mock) as repondre, \
                patch.object(jarvis, "_hud"), \
                patch.object(jarvis, "_afficher_overlay"), \
                patch.object(jarvis, "_hud_status"), \
                patch.object(jarvis, "_tronquer"), \
                patch.object(jarvis, "dire") as dire:
            jarvis.traiter_texte(
                "Bonjour", whisper, historique, flux, reveil)

        self.assertEqual(historique, [
            {"role": "user", "content": "Bonjour"},
            {"role": "assistant", "content": "Réponse texte"},
        ])
        self.assertTrue(repondre.call_args.kwargs["silencieux"])
        dire.assert_not_called()

    def test_chat_confirmation_accepte_oui_sans_micro_ni_appel_llm(self):
        historique = []
        flux, reveil, whisper = object(), object(), object()
        outil = jarvis.registre.get("create_event")
        arguments = {
            "titre": "Rendez-vous dentiste",
            "date": "2026-10-28",
            "heure": "14:30",
            "duree_minutes": 45,
        }
        self.assertIs(agenda.create_event, outil.fonction)

        def repondre_mock(*args, **kwargs):
            jarvis.registre.mettre_en_attente(outil, arguments)
            return jarvis.SENTINEL_CONFIRM, False, False

        with patch.object(jarvis, "repondre_en_ecoutant",
                          side_effect=repondre_mock) as repondre, \
                patch.object(jarvis.registre, "executer",
                             return_value="Événement créé.") as executer, \
                patch.object(jarvis, "capturer") as capturer, \
                patch.object(jarvis, "_hud"), \
                patch.object(jarvis, "_afficher_overlay"), \
                patch.object(jarvis, "_hud_status"), \
                patch.object(jarvis, "_tronquer"), \
                patch.object(jarvis, "dire"):
            jarvis.traiter_texte(
                "Ajoute un rendez-vous", whisper, historique, flux, reveil)
            jarvis.traiter_texte("oui", whisper, historique, flux, reveil)

        self.assertEqual(repondre.call_count, 1)
        capturer.assert_not_called()
        executer.assert_called_once_with(outil, arguments)
        self.assertIsNone(jarvis.registre.nom_en_attente())
        self.assertEqual(historique[-2:], [
            {"role": "user", "content": "oui"},
            {"role": "assistant", "content": "Événement créé."},
        ])

    def test_confirmation_repli_spotify_lance_mpv_apres_oui(self):
        from tools import spotify
        spotify._proposer_repli_mpv("Just the Two of Us")
        historique = []
        with patch.object(jarvis, "repondre_en_ecoutant") as repondre, \
                patch.object(jarvis.registre, "executer",
                             return_value="C'est parti dans mpv.net.") as executer, \
                patch.object(jarvis, "_hud"), \
                patch.object(jarvis, "_afficher_overlay"), \
                patch.object(jarvis, "_hud_status"), \
                patch.object(jarvis, "_tronquer"):
            jarvis.traiter_texte("oui", object(), historique, object(), object())

        repondre.assert_not_called()
        outil, arguments = executer.call_args.args
        self.assertEqual(outil.nom, "lire_musique")
        self.assertEqual(arguments, {"recherche": "Just the Two of Us"})
        self.assertIsNone(jarvis.registre.nom_en_attente())

    def test_chat_confirmation_refuse_non_sans_appel_llm(self):
        historique = []
        outil = jarvis.registre.get("create_event")
        jarvis.registre.mettre_en_attente(outil, {"titre": "Réunion"})

        with patch.object(jarvis, "repondre_en_ecoutant") as repondre, \
                patch.object(jarvis.registre, "executer") as executer, \
                patch.object(jarvis, "_hud"), \
                patch.object(jarvis, "_afficher_overlay"), \
                patch.object(jarvis, "_hud_status"), \
                patch.object(jarvis, "_tronquer"):
            jarvis.traiter_texte("non", object(), historique, object(), object())

        repondre.assert_not_called()
        executer.assert_not_called()
        self.assertIsNone(jarvis.registre.nom_en_attente())

    def test_confirmation_vocale_en_attente_ne_rappelle_pas_le_llm(self):
        historique = []
        outil = jarvis.registre.get("create_event")
        arguments = {"titre": "Rendez-vous dentiste"}
        jarvis.registre.mettre_en_attente(outil, arguments)
        whisper = SimpleNamespace(transcribe=lambda *args, **kwargs: (
            [SimpleNamespace(text="oui")], None))

        with patch.object(jarvis, "repondre_en_ecoutant") as repondre, \
                patch.object(jarvis.registre, "executer",
                             return_value="Événement créé.") as executer, \
                patch.object(jarvis, "_hud"), \
                patch.object(jarvis, "_afficher_overlay"), \
                patch.object(jarvis, "_hud_status"), \
                patch.object(jarvis, "_tronquer"), \
                patch.object(jarvis, "dire"):
            jarvis.traiter(object(), whisper, historique, object(), object())

        repondre.assert_not_called()
        executer.assert_called_once_with(outil, arguments)
        self.assertIsNone(jarvis.registre.nom_en_attente())
        self.assertEqual(historique[-1], {
            "role": "assistant", "content": "Événement créé."})

    def test_chat_document_affiche_question_et_nom_sans_exposer_le_texte_extrait(self):
        question = "Question de l’utilisateur :\nQuel projet choisir ?\n--- DÉBUT : cours.pdf ---\n" + "extrait privé " * 100
        affichage = "Quel projet choisir ?\n📎 cours.pdf"
        historique = []
        flux, reveil, whisper = object(), object(), object()

        def repondre_mock(*args, **kwargs):
            historique.append({"role": "assistant", "content": "Je recommande le projet A."})
            return "Je recommande le projet A.", False, False

        with patch.object(jarvis, "repondre_en_ecoutant",
                          side_effect=repondre_mock), \
                patch.object(jarvis, "_hud") as hud_event, \
                patch.object(jarvis, "_afficher_overlay"), \
                patch.object(jarvis, "_hud_status"), \
                patch.object(jarvis, "_tronquer"), \
                patch.object(jarvis, "dire"):
            jarvis.traiter_texte(
                question, whisper, historique, flux, reveil,
                texte_affiche=affichage)

        self.assertEqual(historique[0]["content"], question.strip())
        hud_event.assert_any_call("dire_vous", affichage)
        self.assertNotIn("extrait privé", affichage)

    def test_document_joint_et_ses_relances_nouvrent_pas_un_autre_fichier(self):
        joint = (
            "Résume ce document.\n--- DÉBUT : datasheet.pdf ---\n"
            "Afficheur 7 segments, anode commune.\n--- FIN : datasheet.pdf ---"
        )
        cas = (
            [{"role": "user", "content": joint}],
            [{"role": "user", "content": joint},
             {"role": "assistant", "content": "Autre résumé"},
             {"role": "user", "content": "Tu as lu tout le document ?"}],
            [{"role": "user", "content": joint},
             {"role": "assistant", "content": "Autre résumé"},
             {"role": "user", "content": "Je parle du dernier document envoyé."}],
        )
        for historique in cas:
            with self.subTest(question=historique[-1]["content"]):
                appels = []

                def repondre_faux(systeme, messages, outils):
                    appels.append((systeme, outils))
                    return SimpleNamespace(
                        stop_reason="end_turn",
                        content=[SimpleNamespace(type="text", text="Résumé du document joint")],
                    )

                fournisseur = SimpleNamespace(
                    disponible=lambda: True,
                    nom="OpenAI",
                    repondre=repondre_faux,
                )
                with patch("core.llm.llm", return_value=fournisseur), \
                        patch.object(jarvis, "_hud"), \
                        patch.object(jarvis, "dire"):
                    resultat = jarvis.repondre(historique, silencieux=True)

                self.assertEqual(resultat, "Résumé du document joint")
                self.assertEqual(historique[-1]["content"], "Résumé du document joint")
                self.assertEqual(appels[0][1], [])
                self.assertIn(
                    datetime.datetime.now().astimezone().date().isoformat(),
                    appels[0][0],
                )
                self.assertIn("pas dans celle du document joint", appels[0][0])
                self.assertIn("ne produis pas un résumé général", appels[0][0])
                self.assertIn("incomplet ou tronqué", appels[0][0])


if __name__ == "__main__":
    unittest.main()
