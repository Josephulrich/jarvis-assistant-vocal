"""Bot Telegram : seul ton compte commande, et rien de sensible n'est possible. Sans reseau."""
import logging
import time
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx

from core import registre, telegram_bot as tg
from core.api_erreurs import ReponseDirecte

MOI = 123456789
JETON = "111111:" + "a" * 35
REGLAGES = {"telegram.token": JETON, "telegram.utilisateur": MOI}


def message(texte="Salut", expediteur=MOI, type_chat="private", age=0, **autres):
    return {"from": {"id": expediteur}, "chat": {"type": type_chat}, "date": time.time() - age, "text": texte, **autres}


class Base(unittest.TestCase):
    def setUp(self):
        registre.charger_outils()
        tg._HISTORIQUE.clear()
        p = patch.object(tg, "reglage", lambda c, d=None: REGLAGES.get(c, d))
        p.start()
        self.addCleanup(p.stop)
        self.client = MagicMock()
        self.client.post.return_value = MagicMock(status_code=200, json=lambda: {"result": True})

    def envois(self):
        return [c.kwargs["json"]["text"] for c in self.client.post.call_args_list if "sendMessage" in c.args[0]]


class AccesTests(Base):
    def test_un_inconnu_n_obtient_rien(self):
        with patch.object(tg, "repondre") as repondre:
            tg.traiter(self.client, message(expediteur=999))
        repondre.assert_not_called()
        self.client.post.assert_not_called()

    def test_groupe_ignore_meme_avec_ton_compte(self):
        with patch.object(tg, "repondre") as repondre:
            tg.traiter(self.client, message(type_chat="group"))
        repondre.assert_not_called()

    def test_sans_utilisateur_pas_de_demarrage(self):
        REGLAGES["telegram.utilisateur"] = 0
        self.addCleanup(REGLAGES.__setitem__, "telegram.utilisateur", MOI)
        self.assertFalse(tg.configure())
        self.assertFalse(tg.demarrer())

    def test_ordre_perime_non_execute(self):
        with patch.object(tg, "repondre") as repondre:
            tg.traiter(self.client, message(age=3600))
        repondre.assert_not_called()
        self.assertIn("pas exécuté", self.envois()[0])

    def test_reponse_envoyee_a_toi_seul(self):
        with patch.object(tg, "repondre", return_value="Coucou"):
            tg.traiter(self.client, message())
        envoi = [c for c in self.client.post.call_args_list if "sendMessage" in c.args[0]][0]
        self.assertEqual(envoi.kwargs["json"]["chat_id"], MOI)


class PermissionsTests(Base):
    def test_rien_de_sensible_dans_la_liste(self):
        for nom in tg.OUTILS_DISTANTS:
            outil = registre.get(nom)
            with self.subTest(outil=nom):
                self.assertIsNotNone(outil, "outil inconnu")
                self.assertFalse(outil.confirmation)
                self.assertFalse(registre.est_n3(nom))
                self.assertNotIn(nom, registre.JAMAIS_A_DISTANCE)

    def test_le_modele_ne_voit_que_la_liste(self):
        self.assertLessEqual({s["name"] for s in tg._schemas()}, tg.OUTILS_DISTANTS)

    def test_outil_hors_liste_refuse_a_l_execution(self):
        for nom in ("envoyer_mail", "lire_mails", "eteindre_pc", "executer_script_python", "lancer_appel", "outil_inconnu"):
            with self.subTest(outil=nom), patch.object(registre, "executer") as executer:
                self.assertIn("au PC", tg._executer(nom, {}))
                executer.assert_not_called()

    def test_tentative_du_modele_bloquee(self):
        appel = SimpleNamespace(type="tool_use", name="envoyer_mail", input={"a": "x"}, id="1")
        fin = SimpleNamespace(type="text", text="Je ne peux pas.")
        modele = MagicMock(disponible=lambda: True)
        modele.repondre.side_effect = [SimpleNamespace(stop_reason="tool_use", content=[appel]),
                                       SimpleNamespace(stop_reason="end_turn", content=[fin])]
        with patch("core.llm.llm", return_value=modele), patch.object(registre, "executer") as executer:
            self.assertEqual(tg.repondre("envoie un mail à Paul"), "Je ne peux pas.")
        executer.assert_not_called()


class EchecTests(Base):
    def test_panne_dite_telle_quelle(self):
        appel = SimpleNamespace(type="tool_use", name="interroger_api", input={"service": "anime"}, id="1")
        modele = MagicMock(disponible=lambda: True)
        modele.repondre.return_value = SimpleNamespace(stop_reason="tool_use", content=[appel])
        with patch("core.llm.llm", return_value=modele), \
                patch.object(tg, "_executer", return_value=ReponseDirecte("AniList est en panne.")):
            self.assertEqual(tg.repondre("note de Naruto ?"), "AniList est en panne.")
        self.assertEqual(modele.repondre.call_count, 1)

    def test_coupure_reseau_ne_tue_pas_l_ecoute(self):
        appels = []

        def poster(*a, **k):
            appels.append(1)
            tg._ETAT["arret"].set()
            raise httpx.ConnectError("coupure")

        tg._ETAT["arret"].clear()
        with patch.object(httpx.Client, "post", side_effect=poster), patch.object(tg, "presenter"):
            tg._ecouter()
        self.assertEqual(len(appels), 1)

    def test_jeton_refuse_arrete_proprement(self):
        tg._ETAT["arret"].clear()
        with patch.object(httpx.Client, "post", return_value=MagicMock(status_code=401)) as poster:
            tg._ecouter()
        poster.assert_called_once()


class VocalTests(Base):
    def test_vocal_trop_long_refuse_sans_telechargement(self):
        with patch.dict(tg._ETAT, transcrire=lambda c: "x"):
            tg.traiter(self.client, message(texte=None, voice={"duration": 600, "file_id": "f"}))
        self.client.get.assert_not_called()
        self.assertIn("trop long", self.envois()[0])

    def test_vocal_transcrit_puis_traite(self):
        self.client.post.return_value = MagicMock(status_code=200, json=lambda: {"result": {"file_path": "v.ogg"}})
        self.client.get.return_value = MagicMock(content=b"OggS")
        with patch.dict(tg._ETAT, transcrire=lambda c: "quelle heure est-il"), \
                patch.object(tg, "repondre", return_value="Il est midi.") as repondre:
            tg.traiter(self.client, message(texte=None, voice={"duration": 3, "file_id": "f"}))
        repondre.assert_called_once_with("quelle heure est-il")


class JetonTests(Base):
    def test_jeton_absent_des_journaux(self):
        logging.getLogger("httpx").setLevel(logging.INFO)
        tg._journal_sans_jeton()
        self.assertGreaterEqual(logging.getLogger("httpx").level, logging.WARNING)

    def test_exception_reseau_sans_jeton_dans_le_journal(self):
        erreur = httpx.ConnectError(f"echec vers {tg.API}/bot{JETON}/getUpdates")
        tg._ETAT["arret"].clear()

        def poster(*a, **k):
            tg._ETAT["arret"].set()
            raise erreur

        with patch.object(httpx.Client, "post", side_effect=poster), self.assertLogs("jarvis.telegram", "WARNING") as journal:
            tg._ecouter()
        self.assertNotIn(JETON, "\n".join(journal.output))


class PresentationTests(Base):
    def test_gras_et_echappement(self):
        self.assertEqual(tg._riche("**Oui** a < b"), "<b>Oui</b> a &lt; b")

    def test_boutons_et_raccourcis_sans_passer_par_le_modele(self):
        for texte in ("Mes rappels", "/rappels"):
            with self.subTest(texte=texte), patch.object(tg, "_executer", return_value="Rien de prévu.") as executer, \
                    patch.object(tg, "repondre") as repondre:
                tg.traiter(self.client, message(texte))
            executer.assert_called_once_with("mes_rappels", {})
            repondre.assert_not_called()

    def test_les_boutons_restent_dans_la_liste_autorisee(self):
        for nom, _ in tg.BOUTONS.values():
            self.assertIn(nom, tg.OUTILS_DISTANTS)

    def test_clavier_au_demarrage(self):
        tg.traiter(self.client, message("/start"))
        envoi = [c for c in self.client.post.call_args_list if "sendMessage" in c.args[0]][0]
        self.assertEqual(envoi.kwargs["json"]["reply_markup"], tg.CLAVIER)


class SavoirTests(Base):
    def test_notion_change_chaque_jour_et_vient_d_une_source(self):
        from tools import api_en_ligne
        self.assertEqual(len(set(api_en_ligne.NOTIONS)), len(api_en_ligne.NOTIONS))
        with patch.object(api_en_ligne, "repondre_api", return_value="Explication") as repondre:
            self.assertEqual(api_en_ligne.notion_du_jour(), "Explication")
        self.assertEqual(repondre.call_args.args[0], "wikipedia")
        self.assertIn(repondre.call_args.args[1], api_en_ligne.NOTIONS)

    def test_panne_de_la_source_dite_clairement(self):
        from tools import api_en_ligne
        panne = ReponseDirecte("Wikipedia est en panne de son côté.")
        with patch.object(api_en_ligne.api_connecteur, "interroger", return_value=panne), \
                patch.object(api_en_ligne, "_reformuler") as reformuler:
            self.assertEqual(api_en_ligne.notion_du_jour(), panne)
        reformuler.assert_not_called()

    def test_veille_suit_les_domaines_reglés(self):
        from tools import api_en_ligne
        with patch.object(api_en_ligne, "reglage", lambda c, d=None: {"telegram.domaines": ["antennes"]}.get(c, d)), \
                patch.object(api_en_ligne, "repondre_api", return_value="ok") as repondre:
            api_en_ligne.veille_domaine()
        self.assertEqual(repondre.call_args.args[:2], ("science_recente", "antennes"))

    def test_boutons_de_savoir_sans_le_modele(self):
        for texte, outil in (("Notion du jour", "notion_du_jour"), ("/veille", "veille_domaine")):
            with self.subTest(texte=texte), patch.object(tg, "_executer", return_value="ok") as executer:
                tg.traiter(self.client, message(texte))
            executer.assert_called_once_with(outil, {})


class ReponseVocaleTests(Base):
    def test_un_vocal_recoit_un_vocal_et_du_texte(self):
        self.client.post.return_value = MagicMock(status_code=200, json=lambda: {"result": {"file_path": "v.ogg"}})
        self.client.get.return_value = MagicMock(content=b"OggS")
        with patch.dict(tg._ETAT, transcrire=lambda c: "bonjour"), patch.object(tg, "repondre", return_value="Salut."), \
                patch.object(tg, "envoyer_vocal") as vocal:
            tg.traiter(self.client, message(texte=None, voice={"duration": 3, "file_id": "f"}))
        vocal.assert_called_once()
        self.assertIn("Salut.", self.envois())

    def test_un_message_ecrit_recoit_du_texte_seulement(self):
        with patch.object(tg, "repondre", return_value="Salut."), patch.object(tg, "envoyer_vocal") as vocal:
            tg.traiter(self.client, message("bonjour"))
        vocal.assert_not_called()

    def test_voix_encodee_au_format_telegram(self):
        import numpy as np
        ogg = tg._vers_ogg(np.zeros(22050, dtype=np.int16), 22050)
        self.assertEqual(ogg[:4], b"OggS")

    def test_panne_de_voix_sans_consequence(self):
        with patch("core.tts.tts", side_effect=RuntimeError("voix")):
            self.assertFalse(tg.envoyer_vocal(self.client, "Salut"))


class MailTests(unittest.TestCase):
    def test_adresses_dictees(self):
        from tools.mail import reparer_adresse
        cas = {"marie8gmail.com": "marie8@gmail.com", "marie arobase gmail point com": "marie@gmail.com",
               "Paul.Durand@Orange.fr": "paul.durand@orange.fr", "paul durand arobase free point fr": "pauldurand@free.fr"}
        for dictee, attendu in cas.items():
            self.assertEqual(reparer_adresse(dictee), attendu)

    def test_adresse_impossible_refusee_sans_brouillon(self):
        from tools import mail
        mail._BROUILLON.clear()
        with patch.object(mail, "MAIL_ADRESSE", "moi@example.com"):
            texte = mail.preparer_mail("marie", "Salut", "Bonjour")
        self.assertIsInstance(texte, ReponseDirecte)
        self.assertEqual(mail._BROUILLON, {})

    def test_adresse_jamais_envoyee_a_un_moteur_de_recherche(self):
        from tools import web
        self.assertIsInstance(web.chercher_web("marie@gmail.com"), ReponseDirecte)


class AccesGoogleTests(unittest.TestCase):
    def test_expiration_dite_clairement(self):
        from core import api_erreurs
        for texte in (api_erreurs.humaniser("get_events", "('invalid_grant: Token has been expired or revoked.')"),
                      api_erreurs.pour_exception("get_events", RuntimeError("invalid_grant"))):
            self.assertIn("accès Google a expiré", texte)


class RappelTests(Base):
    def test_rappel_transmis_sauf_si_discret(self):
        import datetime as dt
        import tempfile
        from pathlib import Path
        from core import proactivite, rappels
        maintenant = dt.datetime.now().astimezone()
        with tempfile.TemporaryDirectory() as d, patch.object(rappels, "FICHIER", Path(d) / "r.sqlite"), \
                patch.object(proactivite, "_voix_prete", return_value=True), patch("core.voix.occupe", return_value=False), \
                patch.object(proactivite, "_pc_utilise", return_value=True), patch.object(proactivite, "_parler"), \
                patch.object(tg, "notifier") as notifier:
            rappels.ajouter(maintenant, "boire de l'eau", "quotidien", discret=True)
            rappels.ajouter(maintenant, "appeler le garage")
            proactivite.annoncer_rappels(maintenant)
        notifier.assert_called_once()
        self.assertIn("appeler le garage", notifier.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
