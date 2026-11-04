"""Un rappel dit a la voix est programme, se repete, et ne parle pas au mauvais moment."""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import proactivite, rappels, routage_intentions
from core.rappels_phrase import comprendre
from tools import rappels as outils
from tools import taches

# Mercredi 4 novembre 2026, 15 h, heure locale de la machine.
MAINTENANT = dt.datetime(2026, 11, 4, 15, 0).astimezone()


def local(jour, heure, minute=0):
    return dt.datetime(2026, 11, jour, heure, minute).astimezone()


class Base(unittest.TestCase):
    def setUp(self):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        p = patch.object(rappels, "FICHIER", Path(dossier.name) / "rappels.sqlite")
        p.start()
        self.addCleanup(p.stop)


class PhraseTests(unittest.TestCase):
    def test_moments(self):
        cas = {
            "demain à 9h de payer le loyer": (local(5, 9), "payer le loyer"),
            "de payer le loyer demain à 9h30": (local(5, 9, 30), "payer le loyer"),
            "dans 20 minutes de sortir le gâteau": (MAINTENANT + dt.timedelta(minutes=20), "sortir le gâteau"),
            "dans une demi-heure d'appeler Paul": (MAINTENANT + dt.timedelta(minutes=30), "appeler Paul"),
            "dans deux heures de partir": (MAINTENANT + dt.timedelta(hours=2), "partir"),
            "ce soir d'arroser les plantes": (local(4, 19), "arroser les plantes"),
            "à 8h ce soir de manger": (local(4, 20), "manger"),
            "demain matin de poster le colis": (local(5, 9), "poster le colis"),
            "lundi à 18h d'appeler le garage": (local(9, 18), "appeler le garage"),
            "vendredi soir de nettoyer": (local(6, 19), "nettoyer"),
            "à midi de déjeuner": (local(5, 12), "déjeuner"),
            "à 16 heures de sortir": (local(4, 16), "sortir"),
            "à 8h de partir": (local(5, 8), "partir"),
        }
        for phrase, (quand, texte) in cas.items():
            with self.subTest(phrase=phrase):
                resultat = comprendre(phrase, MAINTENANT)
                self.assertEqual(resultat["quand"], quand)
                self.assertEqual(resultat["texte"], texte)
                self.assertEqual(resultat["repetition"], "")

    def test_repetitions(self):
        cas = {
            "de prendre mes vitamines tous les jours à 8h": ("quotidien", "prendre mes vitamines"),
            "tous les soirs de fermer la porte": ("quotidien", "fermer la porte"),
            "de sortir les poubelles chaque mardi soir": ("semaine:1", "sortir les poubelles"),
            "tous les lundis et jeudis à 7h de courir": ("semaine:0,3", "courir"),
            "en semaine à 8h de partir": ("semaine:0,1,2,3,4", "partir"),
            "de m'étirer toutes les 2 heures": ("minutes:120", "m'étirer"),
            "de boire toutes les heures": ("minutes:60", "boire"),
        }
        for phrase, (repetition, texte) in cas.items():
            with self.subTest(phrase=phrase):
                resultat = comprendre(phrase, MAINTENANT)
                self.assertEqual(rappels.normaliser_repetition(resultat["repetition"]), repetition)
                self.assertEqual(resultat["texte"], texte)

    def test_ce_soir_dit_tard_reste_ce_soir(self):
        tard = local(4, 21)
        self.assertEqual(comprendre("ce soir de poster le courrier", tard)["quand"], local(4, 22))

    def test_ce_qui_n_est_pas_un_moment(self):
        for phrase in ("poster le courrier", "préparer la réunion de vendredi", "dormir 8 heures",
                       "lire le dossier de demain"):
            with self.subTest(phrase=phrase):
                resultat = comprendre(phrase, MAINTENANT)
                self.assertIsNone(resultat["quand"])
                self.assertEqual(resultat["texte"], phrase)


class RoutageTests(Base):
    def test_rappelle_moi_programme_un_rappel(self):
        nom, arguments = taches.router_taches("rappelle-moi demain à 9h de payer le loyer")
        self.assertEqual(nom, "creer_rappel")
        self.assertEqual(arguments["texte"], "payer le loyer")
        self.assertIn("T09:00:00", arguments["quand"])
        self.assertIn("payer le loyer", outils.creer_rappel(**arguments))

    def test_sans_heure_le_moment_est_laisse_a_jarvis(self):
        nom, arguments = taches.router_taches("rappelle-moi de poster le courrier")
        self.assertEqual((nom, arguments["quand"]), ("creer_rappel", ""))

    def test_une_question_de_memoire_n_est_pas_un_rappel(self):
        for phrase in ("rappelle-moi ce qu'on a dit hier", "rappelle-moi qui est Marie",
                       "rappelle-moi quand on a parlé du drone"):
            with self.subTest(phrase=phrase):
                self.assertIsNone(taches.router_taches(phrase))

    def test_lister_et_annuler(self):
        self.assertEqual(taches.router_taches("quels sont mes rappels ?"), ("mes_rappels", {}))
        self.assertEqual(taches.router_taches("annule le rappel du médecin"),
                         ("annuler_rappel", {"texte": "medecin"}))
        self.assertEqual(taches.router_taches("arrête de me rappeler de boire"),
                         ("annuler_rappel", {"texte": "boire"}))

    def test_aucun_routeur_precedent_ne_vole_la_phrase(self):
        for phrase in ("Rappelle-moi demain à 9h de payer le loyer",
                       "Rappelle-moi d'envoyer un mail à Paul demain à 10h",
                       "Rappelle-moi de regarder l'agenda ce soir",
                       "Rappelle-moi de lancer la musique dans 10 minutes",
                       "Préviens-moi dans 10 minutes de sortir le gâteau",
                       "Tu peux me rappeler de boire de l'eau toutes les 3 heures ?",
                       "Peux-tu me rappeler demain matin d'appeler le médecin",
                       "N'oublie pas de me rappeler de dormir à 23h",
                       "Jarvis rappelle-moi d'aller dormir tous les soirs à 23h30"):
            with self.subTest(phrase=phrase):
                decision = routage_intentions.decider_prioritaire(phrase)
                self.assertIsNotNone(decision)
                self.assertEqual(decision.outil, "creer_rappel")


class OutilTests(Base):
    def test_jarvis_choisit_et_le_dit(self):
        phrase = outils.creer_rappel(texte="poster le courrier")
        self.assertIn("dis-le-moi", phrase)
        self.assertEqual(len(rappels.a_venir()), 1)

    def test_repetition_annoncee_en_clair(self):
        demain = (dt.datetime.now().astimezone() + dt.timedelta(days=1)).replace(hour=23, minute=30)
        phrase = outils.creer_rappel(demain.isoformat(), "dormir", repetition="quotidien")
        self.assertIn("tous les jours à 23h30", phrase)
        self.assertIn("tous les jours à 23h30, dormir", outils.mes_rappels())

    def test_toutes_les_heures_sans_date(self):
        phrase = outils.creer_rappel(texte="boire", repetition="minutes:120")
        self.assertIn("toutes les 2 heures", phrase)

    def test_annuler_un_rappel_repete_l_arrete(self):
        outils.creer_rappel(texte="boire de l'eau", repetition="minutes:120")
        self.assertIn("annulé", outils.annuler_rappel("boire"))
        self.assertEqual(rappels.a_venir(), [])

    def test_repetition_incomprise_refusee(self):
        for valeur in ("toujours", "minutes:1", "semaine:9", "minutes:abc"):
            self.assertEqual(rappels.normaliser_repetition(valeur), "")


class RepetitionTests(Base):
    def test_quotidien(self):
        self.assertEqual(rappels.suivant(local(4, 23, 30), "quotidien", local(4, 23, 30)), local(5, 23, 30))

    def test_jours_de_la_semaine(self):
        self.assertEqual(rappels.suivant(local(4, 8), "semaine:0,3", MAINTENANT), local(5, 8))
        self.assertEqual(rappels.suivant(local(5, 8), "semaine:0,3", local(5, 8)), local(9, 8))

    def test_horaire_ne_parle_pas_la_nuit(self):
        self.assertEqual(rappels.suivant(local(4, 21), "minutes:120", local(4, 21)), local(5, 9))
        self.assertEqual(rappels.suivant(local(4, 15), "minutes:120", local(4, 15)), local(4, 17))

    def test_creneau(self):
        self.assertEqual(rappels.creneau(local(4, 7, 30)), local(4, 9))
        self.assertEqual(rappels.creneau(local(4, 15)), local(4, 19))
        self.assertEqual(rappels.creneau(local(4, 22)), local(5, 9))

    def test_base_ancienne_migree(self):
        import sqlite3
        rappels.FICHIER.parent.mkdir(parents=True, exist_ok=True)
        base = sqlite3.connect(rappels.FICHIER)
        base.execute("CREATE TABLE rappels (id INTEGER PRIMARY KEY, quand TEXT NOT NULL, "
                     "texte TEXT NOT NULL, fait INTEGER NOT NULL DEFAULT 0)")
        base.execute("INSERT INTO rappels (quand, texte) VALUES (?, 'ancien')", (MAINTENANT.isoformat(),))
        base.commit()
        base.close()
        self.assertEqual(rappels.a_venir()[0]["repetition"], "")


class AnnonceTests(Base):
    def annoncer(self, maintenant, present=True, occupe=False):
        with patch.object(proactivite, "_voix_prete", return_value=True), \
                patch("core.voix.occupe", return_value=occupe), \
                patch.object(proactivite, "_pc_utilise", return_value=present), \
                patch.object(proactivite, "_parler") as parler:
            proactivite.annoncer_rappels(maintenant)
        return [appel.args[0] for appel in parler.call_args_list]

    def test_rappel_repete_dit_puis_replanifie(self):
        rappels.ajouter(local(4, 23, 30), "dormir", "quotidien")
        self.assertIn("dormir", self.annoncer(local(4, 23, 30))[0])
        self.assertEqual(rappels.a_venir()[0]["quand"], local(5, 23, 30))

    def test_attend_la_fin_de_l_echange(self):
        rappels.ajouter(local(4, 14), "appeler", "")
        self.assertEqual(self.annoncer(MAINTENANT, occupe=True), [])
        self.assertEqual(len(rappels.a_venir()), 1)
        self.assertEqual(len(self.annoncer(MAINTENANT)), 1)
        self.assertEqual(rappels.a_venir(), [])

    def test_discret_se_tait_si_personne_mais_reste_programme(self):
        rappels.ajouter(local(4, 23, 30), "dormir", "quotidien", discret=True)
        self.assertEqual(self.annoncer(local(4, 23, 30), present=False), [])
        self.assertEqual(rappels.a_venir()[0]["quand"], local(5, 23, 30))

    def test_repetition_tres_en_retard_se_tait(self):
        rappels.ajouter(local(4, 23, 30), "dormir", "quotidien")
        self.assertEqual(self.annoncer(local(5, 9)), [])
        self.assertEqual(rappels.a_venir()[0]["quand"], local(5, 23, 30))

    def test_rappel_unique_toujours_dit_meme_en_retard(self):
        rappels.ajouter(local(3, 9), "payer le loyer")
        self.assertIn("Je devais te rappeler de payer le loyer", self.annoncer(MAINTENANT)[0])

    def test_echec_de_parole_ne_perd_pas_le_rappel(self):
        rappels.ajouter(local(4, 14), "appeler")
        with patch.object(proactivite, "_voix_prete", return_value=True), \
                patch("core.voix.occupe", return_value=False), \
                patch.object(proactivite, "_parler", side_effect=RuntimeError("son")):
            proactivite.annoncer_rappels(MAINTENANT)
        self.assertEqual(len(rappels.a_venir()), 1)

    def test_detection_de_presence_sans_mock(self):
        self.assertIsInstance(proactivite._pc_utilise(), bool)


class HumainTests(unittest.TestCase):
    def test_il_redit_tes_mots_a_la_deuxieme_personne(self):
        phrase = rappels.confirmation("prendre mes vitamines", MAINTENANT + dt.timedelta(minutes=2), MAINTENANT)
        self.assertIn("je te fais penser à prendre tes vitamines dans 2 minutes", phrase)

    def test_le_moment_est_dit_comme_a_l_oral(self):
        cas = ((MAINTENANT + dt.timedelta(minutes=1), "dans une minute"),
               (local(4, 21, 5), "ce soir à 21h05"), (local(4, 16), "cet après-midi à 16h"),
               (local(5, 9), "demain à 9h"))
        for quand, attendu in cas:
            self.assertEqual(rappels.moment_parle(quand, MAINTENANT), attendu)

    def test_jamais_le_ton_machine(self):
        for texte in ("boire de l'eau", "aller dormir", "il est l'heure d'aller dormir", "t'étirer"):
            for _ in range(20):
                phrase = rappels.annonce({"quand": MAINTENANT, "texte": texte}, MAINTENANT)
                self.assertNotIn("Rappel :", phrase)
                self.assertNotIn("pense à il", phrase)
                self.assertNotIn("de aller", phrase)
                self.assertTrue(texte in phrase)


class RoutineTests(Base):
    ROUTINE = [{"texte": "dormir", "heure": "23:30"}, {"texte": "boire", "toutes_minutes": 180}]

    def test_posee_une_fois_et_discrete(self):
        rappels.semer(self.ROUTINE, MAINTENANT)
        rappels.semer(self.ROUTINE, MAINTENANT)
        prevus = rappels.a_venir()
        self.assertEqual([r["texte"] for r in prevus], ["boire", "dormir"])
        self.assertTrue(all(r["discret"] for r in prevus))
        self.assertEqual(prevus[1]["quand"], local(4, 23, 30))

    def test_annulee_elle_ne_revient_pas(self):
        rappels.semer(self.ROUTINE, MAINTENANT)
        rappels.annuler("dormir")
        rappels.semer(self.ROUTINE, MAINTENANT)
        self.assertEqual([r["texte"] for r in rappels.a_venir()], ["boire"])

    def test_entree_invalide_ignoree(self):
        rappels.semer([{"texte": "x", "heure": "pas une heure"}, {"heure": "10:00"}, "n'importe quoi"], MAINTENANT)
        self.assertEqual(rappels.a_venir(), [])


if __name__ == "__main__":
    unittest.main()
