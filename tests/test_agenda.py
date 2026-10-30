import datetime as dt
import unittest
from unittest.mock import patch

from core.registre import get, schemas_api
from tools import agenda


class Reponse:
    def execute(self):
        return {"id": "event-1"}


class Evenements:
    def __init__(self):
        self.insertion = None

    def insert(self, **kwargs):
        self.insertion = kwargs
        return Reponse()


class Service:
    def __init__(self):
        self.evenements = Evenements()

    def events(self):
        return self.evenements


class CreationEvenementTest(unittest.TestCase):
    def test_create_event_insere_sur_agenda_principal_avec_fuseau_local(self):
        service = Service()
        debut = dt.datetime(2026, 11, 2, 15, 30).astimezone()
        with patch.object(agenda, "_service", return_value=service), \
                patch.object(agenda, "reglage", return_value="primary"):
            resultat = agenda.create_event(
                "  Rendez-vous médical  ", "2026-11-02", "15h30", 45)

        self.assertIn("Rendez-vous médical", resultat)
        self.assertEqual(service.evenements.insertion["calendarId"], "primary")
        self.assertEqual(service.evenements.insertion["body"], {
            "summary": "Rendez-vous médical",
            "start": {"dateTime": debut.isoformat()},
            "end": {"dateTime": (debut + dt.timedelta(minutes=45)).isoformat()},
        })

    def test_creation_requiert_une_confirmation_et_n_est_pas_exposee_en_mcp(self):
        outil = get("create_event")

        self.assertIsNotNone(outil)
        self.assertTrue(outil.confirmation)
        self.assertFalse(outil.mcp_expose)
        self.assertIn("15", outil.annonce({
            "titre": "Rendez-vous", "date": "2026-11-02", "heure": "15h",
            "duree_minutes": 60,
        }))

    def test_creation_est_disponible_au_modele_local_mais_reste_confirmee(self):
        schemas = schemas_api(local_seulement=True, modules={"agenda"})
        noms = {schema["name"] for schema in schemas}

        self.assertIn("create_event", noms)
        self.assertNotIn("delete_event", noms)
        self.assertNotIn("get_events", noms)
        self.assertTrue(get("create_event").confirmation)

    def test_refuse_les_dates_heures_et_durees_invalides_sans_connexion_google(self):
        cas_invalides = (
            ("Réunion", "date inconnue", "15h", 60, "Date non reconnue"),
            ("Réunion", "2026-11-02", "29h", 60, "00:00 et 23:59"),
            ("Réunion", "2026-11-02", "15h", 0, "durée"),
            ("Réunion", "2026-11-02", "15h", 1441, "durée"),
            ("", "2026-11-02", "15h", 60, "titre"),
        )
        with patch.object(agenda, "_service") as service:
            for titre, date, heure, duree, attendu in cas_invalides:
                with self.subTest(attendu=attendu):
                    resultat = agenda.create_event(titre, date, heure, duree)
                    self.assertIn(attendu, resultat)
            service.assert_not_called()

    def test_explique_clairement_l_absence_du_client_oauth_agenda(self):
        message = agenda._msg_config(
            FileNotFoundError("identifiants Google absents (google_credentials.json)."))

        self.assertIn("La configuration IMAP", message)
        self.assertIn("docs/agenda.md", message)
        self.assertIn("uv run python -m tools.agenda", message)


if __name__ == "__main__":
    unittest.main()
