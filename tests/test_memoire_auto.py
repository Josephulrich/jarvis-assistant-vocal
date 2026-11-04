"""Memoire automatique et rappels dates : ils marchent sans qu'on y pense."""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import apprentissage, memoire, proactivite, rappels


class Isolation(unittest.TestCase):
    def setUp(self):
        self.dossier = tempfile.TemporaryDirectory()
        self.addCleanup(self.dossier.cleanup)
        racine = Path(self.dossier.name)
        for cible, attribut, nom in ((memoire, "FICHIER", "memory.json"),
                                     (memoire, "ANCIEN", "memoire.json"),
                                     (rappels, "FICHIER", "rappels.sqlite")):
            p = patch.object(cible, attribut, racine / nom)
            p.start()
            self.addCleanup(p.stop)
        apprentissage._EN_ATTENTE.clear()


class RetenirTests(Isolation):
    def test_chaque_categorie(self):
        memoire.retenir("preference", "aime le cafe noir", "cafe")
        memoire.retenir("personne", "sa soeur", "Marie")
        memoire.retenir("projet", "un drone", "drone")
        memoire.retenir("fait", "technicien biomedical")
        m = memoire.charger()
        self.assertEqual(m["preferences"]["cafe"], "aime le cafe noir")
        self.assertEqual(m["people"]["Marie"], "sa soeur")
        self.assertEqual(m["projects"]["drone"], "un drone")
        self.assertEqual(m["facts"], ["technicien biomedical"])

    def test_pas_de_doublon(self):
        self.assertEqual(memoire.retenir("fait", "habite Marseille"), 1)
        self.assertEqual(memoire.retenir("fait", "habite Marseille"), 0)

    def test_une_valeur_nouvelle_remplace_l_ancienne(self):
        memoire.retenir("preference", "cafe noir", "cafe")
        self.assertEqual(memoire.retenir("preference", "cafe au lait", "cafe"), 1)
        self.assertEqual(memoire.charger()["preferences"]["cafe"], "cafe au lait")

    def test_consigne_bornee(self):
        for i in range(120):
            memoire.retenir("fait", f"fait numero {i}")
        texte = memoire.texte_pour_systeme(memoire.charger())
        self.assertIn("fait numero 119", texte)
        self.assertNotIn("fait numero 3 ", texte)


class ApprentissageTests(Isolation):
    def _noter(self, *phrases):
        with patch.object(apprentissage, "reglage", lambda c, d=None: d):
            for phrase in phrases:
                apprentissage.noter(phrase)

    def test_phrases_trop_courtes_ignorees(self):
        self._noter("Oui.", "Non merci")
        self.assertEqual(apprentissage._EN_ATTENTE, [])

    def test_digerer_retient_et_vide_la_file(self):
        self._noter("Je suis technicien biomedical a Marseille.")
        with patch.object(apprentissage, "extraire", return_value=[
                {"categorie": "fait", "cle": "metier", "contenu": "technicien biomedical"}]) as extraire:
            self.assertEqual(apprentissage.digerer(), 1)
        extraire.assert_called_once()
        self.assertEqual(apprentissage._EN_ATTENTE, [])
        self.assertIn("technicien biomedical", memoire.charger()["facts"])

    def test_panne_du_modele_sans_consequence(self):
        self._noter("Je suis technicien biomedical a Marseille.")
        with patch.object(apprentissage, "extraire", side_effect=OSError("panne")):
            self.assertEqual(apprentissage.digerer(), 0)

    def test_jamais_de_modele_cloud(self):
        valeurs = {"memoire.modele": "gemma4:cloud"}
        with patch.object(apprentissage, "reglage", lambda c, d=None: valeurs.get(c, d)), \
                self.assertRaises(ValueError):
            apprentissage.extraire(["Je vis a Lyon depuis deux ans."])


MAINTENANT = dt.datetime(2026, 11, 4, 12, 0, tzinfo=dt.timezone(dt.timedelta(hours=1)))


class RappelsTests(Isolation):
    def test_un_rappel_du_est_rendu_une_fois(self):
        identifiant = rappels.ajouter(MAINTENANT - dt.timedelta(minutes=1), "appeler le medecin")
        self.assertEqual([r["id"] for r in rappels.dus(MAINTENANT)], [identifiant])
        rappels.marquer_fait(identifiant)
        self.assertEqual(rappels.dus(MAINTENANT), [])

    def test_un_rappel_futur_attend(self):
        rappels.ajouter(MAINTENANT + dt.timedelta(hours=1), "plus tard")
        self.assertEqual(rappels.dus(MAINTENANT), [])

    def test_en_clair(self):
        demain = MAINTENANT + dt.timedelta(days=1)
        self.assertEqual(rappels.en_clair(demain.replace(hour=18), MAINTENANT), "demain à 18h")
        self.assertEqual(rappels.en_clair(MAINTENANT.replace(hour=9, minute=5), MAINTENANT),
                         "aujourd'hui à 9h05")

    def test_jour_cite_prime_sur_la_date_du_modele(self):
        mercredi = dt.datetime(2026, 11, 4, 9, 0, tzinfo=dt.timezone.utc)
        lundi = rappels.sur_le_jour(mercredi, "lundi", mercredi.replace(hour=5))
        self.assertEqual((lundi.day, lundi.hour), (9, 9))

    def test_meme_jour_cite_la_semaine_suivante_si_date_differente(self):
        mercredi = dt.datetime(2026, 11, 4, 9, 0, tzinfo=dt.timezone.utc)
        jeudi = dt.datetime(2026, 11, 5, 9, 0, tzinfo=dt.timezone.utc)
        self.assertEqual(rappels.sur_le_jour(jeudi, "mercredi", mercredi).day, 11)

    def test_jour_absent_ou_coherent_sans_effet(self):
        mercredi = dt.datetime(2026, 11, 4, 9, 0, tzinfo=dt.timezone.utc)
        self.assertEqual(rappels.sur_le_jour(mercredi, ""), mercredi)
        self.assertEqual(rappels.sur_le_jour(mercredi, "mercredi"), mercredi)

    def test_calendrier_nomme_les_jours(self):
        texte = rappels.calendrier(dt.date(2026, 11, 4), jours=6)
        self.assertTrue(texte.startswith("mercredi 2026-11-04"))
        self.assertIn("lundi 2026-11-09", texte)

    def test_rappel_manque_annonce_comme_tel(self):
        ancien = {"quand": MAINTENANT - dt.timedelta(hours=3), "texte": "sortir le chien"}
        self.assertIn("Rappel manqué", rappels.annonce(ancien, MAINTENANT))
        recent = {"quand": MAINTENANT - dt.timedelta(minutes=1), "texte": "sortir le chien"}
        self.assertEqual(rappels.annonce(recent, MAINTENANT), "Rappel : sortir le chien.")

    def test_outil_refuse_une_date_passee(self):
        from tools import rappels as outils
        self.assertIn("deja passee", outils.creer_rappel("2020-01-01T10:00:00", "trop tard"))
        self.assertEqual(rappels.a_venir(), [])

    def test_outil_refuse_une_date_illisible(self):
        from tools import rappels as outils
        self.assertIn("pas compris", outils.creer_rappel("demain", "appeler"))

    def test_outil_programme_et_annule(self):
        from tools import rappels as outils
        futur = (dt.datetime.now() + dt.timedelta(days=2)).replace(microsecond=0).isoformat()
        self.assertIn("C'est note", outils.creer_rappel(futur, "appeler le medecin"))
        self.assertIn("appeler le medecin", outils.mes_rappels())
        self.assertIn("1 rappel", outils.annuler_rappel("medecin"))
        self.assertEqual(rappels.a_venir(), [])

    def test_annonce_marquee_seulement_si_elle_a_ete_dite(self):
        rappels.ajouter(MAINTENANT - dt.timedelta(minutes=1), "appeler")
        with patch.object(proactivite, "_voix_prete", return_value=True),                 patch.object(proactivite, "_parler", side_effect=OSError("voix coupee")):
            proactivite.annoncer_rappels(MAINTENANT)
        self.assertEqual(len(rappels.dus(MAINTENANT)), 1)
        with patch.object(proactivite, "_voix_prete", return_value=True),                 patch.object(proactivite, "_parler") as parler:
            proactivite.annoncer_rappels(MAINTENANT)
        parler.assert_called_once_with("Rappel : appeler.")
        self.assertEqual(rappels.dus(MAINTENANT), [])

    def test_pas_d_annonce_si_la_voix_n_est_pas_prete(self):
        rappels.ajouter(MAINTENANT - dt.timedelta(minutes=1), "appeler")
        with patch.object(proactivite, "_voix_prete", return_value=False), \
                patch.object(proactivite, "_parler") as parler:
            proactivite.annoncer_rappels(MAINTENANT)
        parler.assert_not_called()
        self.assertEqual(len(rappels.dus(MAINTENANT)), 1)


if __name__ == "__main__":
    unittest.main()
