import datetime as dt
import unittest
from unittest.mock import patch

from tools import agenda


class Reponse:
    def __init__(self, resultat):
        self.resultat = resultat

    def execute(self):
        return self.resultat


class EvenementsProchesTest(unittest.TestCase):
    class ServiceEvenements:
        def __init__(self):
            self.parametres = None

        def calendarList(self):
            return self

        def events(self):
            return self

        def list(self, **kwargs):
            self.parametres = kwargs
            return Reponse({"items": [
                {"id": "event-1", "summary": "Revue", "start": {
                    "dateTime": "2026-10-27T09:15:00+01:00"},
                 "location": "Salle 2", "description": "Objectif",
                 "organizer": {"email": "organisateur@example.com"},
                 "attendees": [{"email": "marc@example.com"}]},
                {"id": "all-day", "summary": "Jour férié",
                 "start": {"date": "2026-10-27"}},
            ]})

    def test_evenements_details_et_agenda_sans_oauth_interactif(self):
        service = self.ServiceEvenements()
        debut = dt.datetime(2026, 10, 27, 9, 0, tzinfo=dt.timezone(dt.timedelta(hours=1)))
        fin = debut + dt.timedelta(minutes=15)
        with patch.object(agenda, "_service", return_value=service) as connecter, \
                patch.object(agenda, "_calendriers", return_value={
                    "primary": {"nom": "Personnel", "role": "owner"}
                }):
            evenements = agenda.evenements_entre(debut, fin)

        connecter.assert_called_once_with(sans_interaction=True)
        self.assertEqual(len(evenements), 1)
        self.assertEqual(evenements[0]["titre"], "Revue")
        self.assertEqual(evenements[0]["lieu"], "Salle 2")
        self.assertEqual(evenements[0]["organisateur"], "organisateur@example.com")
        self.assertEqual(evenements[0]["participants"], ["marc@example.com"])
        self.assertEqual(service.parametres["maxResults"], 50)


if __name__ == "__main__":
    unittest.main()
