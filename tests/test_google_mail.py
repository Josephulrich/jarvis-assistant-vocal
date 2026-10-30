import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from core import google_mail


class OAuthGmailTest(unittest.TestCase):
    def setUp(self):
        google_mail._SERVICES.clear()
        self.temporaire = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporaire.cleanup)
        dossier = Path(self.temporaire.name)
        self.identifiants = dossier / "client.json"
        self.identifiants.write_text("{}", encoding="utf-8")
        self.jeton = dossier / "google_mail_token.json"
        self.credential = Mock()
        self.credential.valid = True
        self.credential.has_scopes.return_value = True
        self.credential.to_json.return_value = '{"token": "local"}'
        self.client = Mock()

    def _mocks(self, adresse_profil):
        self.client.users.return_value.getProfile.return_value.execute.return_value = {
            "emailAddress": adresse_profil,
        }
        flow = Mock()
        flow.run_local_server.return_value = self.credential
        return (
            patch("google.oauth2.credentials.Credentials.from_authorized_user_file"),
            patch("google_auth_oauthlib.flow.InstalledAppFlow.from_client_secrets_file",
                  return_value=flow),
            patch("googleapiclient.discovery.build", return_value=self.client),
        )

    def test_autorise_google_et_stocke_le_jeton_localement(self):
        mocks = self._mocks("moi@example.com")
        with patch.object(google_mail, "_chemin", side_effect=lambda cle, defaut: {
                "mail.credentials": self.identifiants,
                "mail.token": self.jeton,
        }[cle]):
            with mocks[0], mocks[1] as flow, mocks[2] as build:
                service = google_mail.service("moi@example.com")

        self.assertIs(service, self.client)
        self.assertTrue(self.jeton.exists())
        self.assertEqual(self.jeton.read_text(encoding="utf-8"), '{"token": "local"}')
        self.assertEqual(flow.call_args.args[1], google_mail.SCOPES)
        build.assert_called_once_with(
            "gmail", "v1", credentials=self.credential, cache_discovery=False)

    def test_refuse_un_compte_google_different_sans_enregistrer_son_jeton(self):
        mocks = self._mocks("autre@example.com")
        with patch.object(google_mail, "_chemin", side_effect=lambda cle, defaut: {
                "mail.credentials": self.identifiants,
                "mail.token": self.jeton,
        }[cle]):
            with mocks[0], mocks[1], mocks[2]:
                with self.assertRaisesRegex(RuntimeError, "mail.adresse"):
                    google_mail.service("moi@example.com")

        self.assertFalse(self.jeton.exists())

    def test_mode_silencieux_nouvre_pas_de_fenetre_oauth(self):
        identifiants_absents = self.identifiants.parent / "absent.json"
        with patch.object(google_mail, "_chemin", side_effect=lambda cle, defaut: {
                "mail.credentials": identifiants_absents,
                "mail.token": self.jeton,
        }[cle]), patch(
                "google_auth_oauthlib.flow.InstalledAppFlow.from_client_secrets_file"
        ) as flow:
            with self.assertRaisesRegex(RuntimeError, "mail_auth"):
                google_mail.service("moi@example.com", sans_interaction=True)

        flow.assert_not_called()
        self.assertFalse(self.jeton.exists())

    def test_absence_du_client_oauth_explique_les_prochaines_etapes(self):
        identifiants_absents = self.identifiants.parent / "absent.json"
        with patch.object(google_mail, "_chemin", side_effect=lambda cle, defaut: {
                "mail.credentials": identifiants_absents,
                "mail.token": self.jeton,
        }[cle]):
            with self.assertRaises(FileNotFoundError) as contexte:
                google_mail.service("moi@example.com")

        message = str(contexte.exception)
        self.assertIn("mot de passe indiqué dans config.yaml ne remplace pas", message)
        self.assertIn("active l'API Gmail", message)


if __name__ == "__main__":
    unittest.main()
