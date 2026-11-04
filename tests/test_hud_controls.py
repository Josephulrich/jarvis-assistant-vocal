"""Tests sans reseau du tiroir de configuration rapide du HUD."""
import json
import unittest
from unittest.mock import patch

import hud


class HudControlsTests(unittest.TestCase):
    def test_bascule_mode_reutilise_la_whitelist_du_panneau(self):
        attendu = {"ok": True, "message": "Mode hybride actif."}
        with patch("core.panneau._definir_reglage", return_value=attendu) as regler, \
                patch.object(hud, "_synchroniser_controles") as synchroniser:
            resultat = hud._appliquer_controle({"action": "mode", "valeur": "hybride"})

        self.assertEqual(resultat, attendu)
        regler.assert_called_once_with("mode", "hybride")
        synchroniser.assert_called_once_with()

    def test_modele_cloud_transmet_fournisseur_et_profil(self):
        with patch("core.panneau._definir_actif",
                   return_value={"ok": True, "message": "ok"}) as definir, \
                patch.object(hud, "_synchroniser_controles"):
            resultat = hud._appliquer_controle({
                "action": "modele_cloud",
                "fournisseur": "openai",
                "modele": "gpt-test",
                "profil": "qualite",
            })

        self.assertTrue(resultat["ok"])
        definir.assert_called_once_with(
            "cloud", "gpt-test", profil="qualite", fournisseur="openai")

    def test_moteur_voix_reinitialise_par_le_panneau(self):
        with patch("core.panneau._definir_reglage",
                   return_value={"ok": True, "message": "ok"}) as regler, \
                patch.object(hud, "_synchroniser_controles"):
            resultat = hud._appliquer_controle({
                "action": "moteur_voix", "valeur": "elevenlabs"})

        self.assertTrue(resultat["ok"])
        regler.assert_called_once_with("tts.moteur", "elevenlabs")

    def test_etat_public_ne_renvoie_aucun_secret(self):
        valeurs = {
            "mode": "hybride",
            "openai.cle": "secret-openai-a-ne-jamais-renvoyer",
            "anthropic.cle": "secret-anthropic-a-ne-jamais-renvoyer",
            "elevenlabs.cle": "secret-eleven-a-ne-jamais-renvoyer",
            "openai.modele": "gpt-test",
            "openai.modele_qualite": "gpt-test-pro",
            "anthropic.modele": "claude-test",
            "anthropic.modele_qualite": "claude-test-pro",
            "ollama.modele": "qwen-test",
            "tts.moteur": "elevenlabs",
            "elevenlabs.voix": "voice-id-public",
            "elevenlabs.modele": "eleven_flash_v2_5",
            "serveur.port": 8790,
        }

        def lire(cle, default=None):
            return valeurs.get(cle, default)

        with patch("core.config.reglage", side_effect=lire), \
                patch("core.cloud.fournisseur", return_value="openai"), \
                patch("core.cloud.modele", return_value="gpt-test"), \
                patch("core.panneau._openai_etat", return_value={
                    "configure": True, "joignable": True,
                    "catalogue": [{"nom": "gpt-test", "role": "Test",
                                   "accessible": True}],
                }), \
                patch("core.panneau._elevenlabs_voix", return_value={
                    "configure": True, "joignable": True,
                    "voix": [{"id": "voice-id-public", "nom": "Jarvis"}],
                    "erreur": "",
                }), \
                patch("core.panneau._ollama_installes",
                      return_value=[{"nom": "qwen-test", "taille_go": 1.0}]), \
                patch("core.panneau._ollama_joignable", return_value=True):
            donnees = hud._etat_controles()

        brut = json.dumps(donnees)
        self.assertTrue(donnees["ok"])
        self.assertNotIn("secret-openai", brut)
        self.assertNotIn("secret-anthropic", brut)
        self.assertNotIn("secret-eleven", brut)


class CurseurCerveauTests(unittest.TestCase):
    def appliquer(self, valeur, valeurs=None):
        from core import panneau
        valeurs = {"ollama.modele": "granite4.2:8b", "ollama.modele_cloud": "gemma4:cloud",
                   "ollama.cerveau_cloud": False, **(valeurs or {})}
        with patch.object(panneau, "reglage", side_effect=lambda c, d=None: valeurs.get(c, d)), \
                patch.object(panneau, "definir") as definir, \
                patch("core.routage.definir_mode") as mode:
            return panneau.definir_cerveau(valeur), definir, mode

    def test_bascule_immediate_dans_les_deux_sens(self):
        for valeur, attendu in (("local", False), ("cloud", True)):
            resultat, definir, mode = self.appliquer(valeur)
            self.assertTrue(resultat["ok"])
            definir.assert_called_once_with("ollama.cerveau_cloud", attendu)
            mode.assert_called_once()

    def test_refus(self):
        self.assertFalse(self.appliquer("n'importe quoi")[0]["ok"])
        resultat, definir, _ = self.appliquer("cloud", {"ollama.modele_cloud": ""})
        self.assertFalse(resultat["ok"])
        definir.assert_not_called()

    def test_noms_courts(self):
        from core import panneau
        self.assertEqual(panneau._nom_court("granite4.2:8b"), "Granite")
        self.assertEqual(panneau._nom_court("gemma4:cloud"), "Gemma")

    def test_en_local_la_phrase_ne_part_pas_a_l_aiguilleur_cloud(self):
        from core import aiguilleur
        valeurs = {"aiguilleur.actif": True, "aiguilleur.modele": "gemma4:cloud",
                   "ollama.cerveau_cloud": False}
        with patch.object(aiguilleur, "reglage", side_effect=lambda c, d=None: valeurs.get(c, d)), \
                patch.object(aiguilleur, "_demander") as demander:
            self.assertIsNone(aiguilleur.choisir("quelle heure est-il a Tokyo"))
        demander.assert_not_called()


if __name__ == "__main__":
    unittest.main()
