"""Connecteur d'API, erreurs dites humainement, anonymat. Aucun appel reseau reel ici
(les vrais appels : uv run python tests/verifier_api.py)."""
import re
import unittest
from unittest.mock import MagicMock, patch

import httpx

from core import anonymat, api_connecteur, api_erreurs, registre
from core.api_catalogue import SERVICES
from core.api_erreurs import ReponseDirecte

PLACEHOLDERS = {"q", "lat", "lon", "annee", "annee_passee"}


def reponse(code=200, json_=None, texte=""):
    r = MagicMock(status_code=code, text=texte)
    r.json.return_value = json_ if json_ is not None else {}
    return r


class FauxClient:
    def __init__(self, resultat):
        self.resultat = resultat
        self.urls = []
        self.corps = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def _repondre(self, url):
        self.urls.append(url)
        if isinstance(self.resultat, Exception):
            raise self.resultat
        return self.resultat

    def get(self, url, **kw):
        return self._repondre(url)

    def post(self, url, content=None, **kw):
        self.corps = content
        return self._repondre(url)


class Base(unittest.TestCase):
    def appeler(self, ident, recherche, resultat, anonyme=False):
        self.faux = FauxClient(resultat)
        with patch.object(anonymat, "client", return_value=self.faux), \
                patch.object(anonymat, "assurer_tor", return_value=(True, "")):
            return api_connecteur.interroger(ident, recherche, anonyme=anonyme)


class CatalogueTests(unittest.TestCase):
    def test_entrees_valides(self):
        for ident, s in SERVICES.items():
            with self.subTest(service=ident):
                self.assertTrue(s["url"].startswith("https://"))
                self.assertLessEqual(set(re.findall(r"\{(\w+)\}", s["url"])), PLACEHOLDERS)
                self.assertTrue(set(s["secours"]) <= set(SERVICES), s["secours"])
                self.assertNotRegex(s["url"], r"api_key=(?!DEMO_KEY)")

    def test_un_seul_outil_et_lecture_seule(self):
        registre.charger_outils()
        outil = registre.get("interroger_api")
        self.assertFalse(outil.confirmation)
        self.assertFalse(outil.mcp_expose)
        self.assertIn("interroger_api", registre.SOURCES_EXTERNES)


class MiseEnFormeTests(Base):
    def test_champs_gardes(self):
        donnees = {"data": [{"title": "Naruto", "score": 8.0, "autre": "x"}]}
        texte = self.appeler("anime_jikan", "naruto", reponse(json_=donnees))
        self.assertIn("title : Naruto", texte)
        self.assertNotIn("autre", texte)

    def test_html_retire(self):
        donnees = [{"show": {"name": "X", "summary": "<p>Un <b>bon</b> film</p>"}}]
        self.assertIn("Un bon film", self.appeler("series", "x", reponse(json_=donnees)))

    def test_date_lisible(self):
        donnees = {"features": [{"properties": {"place": "Lyon", "mag": 5, "time": 1793778012288}}]}
        self.assertRegex(self.appeler("seismes", "", reponse(json_=donnees)), r"2026-\d\d-\d\d")

    def test_rien_trouve_n_est_pas_une_panne(self):
        texte = self.appeler("anime_jikan", "zzz", reponse(json_={"data": []}))
        self.assertIsInstance(texte, ReponseDirecte)
        self.assertIn("rien trouvé", texte)

    def test_recherche_vide_demandee(self):
        self.assertIn("Dis-moi", api_connecteur.interroger("anime", "", anonyme=False))

    def test_recherche_avec_guillemets_garde_un_json_valide(self):
        import json
        self.appeler("anime", 'a"b', reponse(json_={}))
        self.assertEqual(json.loads(self.faux.corps)["variables"]["q"], 'a"b')


class ErreursTests(Base):
    def verifier(self, texte, attendu):
        self.assertIsInstance(texte, ReponseDirecte)
        self.assertIn(attendu, texte)
        self.assertNotRegex(texte, r"\b[45]\d\d\b|Error|Traceback|http")

    def test_api_disparue_avec_solution(self):
        texte = self.appeler("anime_jikan", "x", reponse(404))
        self.verifier(texte, "n'est plus valable")
        self.assertIn("Je te propose", texte)

    def test_chaque_panne_a_sa_phrase(self):
        cas = ((403, "clé"), (429, "patienter"), (503, "en panne"), (410, "n'est plus valable"))
        for code, attendu in cas:
            self.verifier(self.appeler("anime_jikan", "x", reponse(code)), attendu)

    def test_exceptions(self):
        requete = httpx.Request("GET", "https://exemple.org")
        self.verifier(self.appeler("anime_jikan", "x", httpx.ReadTimeout("t", request=requete)), "trop de temps")
        self.verifier(self.appeler("anime_jikan", "x", httpx.ConnectError("c", request=requete)), "joindre")

    def test_format_change(self):
        r = reponse()
        r.json.side_effect = ValueError("pas du json")
        self.verifier(self.appeler("anime_jikan", "x", r), "changé sa façon")

    def test_fermeture_annoncee_dans_une_reponse_200(self):
        fermee = {"success": False, "data": None, "errors": [{"message": "This API version has been deprecated"}]}
        self.verifier(self.appeler("anime_jikan", "x", reponse(json_=fermee)), "n'est plus valable")

    def test_404_sur_un_nom_n_accuse_pas_l_api(self):
        texte = self.appeler("pokemon", "pikachoux", reponse(404))
        self.assertIn("ne trouve rien", texte)

    def test_sans_secours_propose_le_web(self):
        self.assertIn("web", self.appeler("blague", "", reponse(500)))

    def test_refus_tor_explique(self):
        self.verifier(self.appeler("anime_jikan", "x", reponse(403), anonyme=True), "connexions anonymes")

    def test_tout_outil_humanise(self):
        brut = "HTTPSConnectionPool(host='x', port=443): Max retries exceeded"
        self.assertNotIn("Pool", api_erreurs.humaniser("trier_mails", brut))
        self.assertEqual(api_erreurs.humaniser("meteo", "Il fait 12 degrés."), "Il fait 12 degrés.")
        self.assertNotIn("Boom", api_erreurs.pour_exception("meteo", RuntimeError("Boom")))

    def test_reponse_directe_non_balisee(self):
        texte = ReponseDirecte("Panne.")
        self.assertIs(registre.baliser_externe("interroger_api", texte), texte)
        self.assertIn("NON FIABLE", registre.baliser_externe("interroger_api", "contenu du site"))


class AnonymatTests(Base):
    def test_donnees_personnelles_retirees(self):
        with patch.object(anonymat, "reglage", lambda c, d=None: {"assistant.prenom_utilisateur": "Camille"}.get(c, d)):
            propre, retires = anonymat.nettoyer(
                "Camille camille@exemple.fr 06 12 34 56 78 FR76 3000 6000 0112 3456 7890 189 4111 1111 1111 1111 meteo")
        self.assertEqual(propre, "meteo")
        self.assertEqual(set(retires), {"adresse mail", "téléphone", "IBAN", "carte bancaire", "ton nom"})

    def test_texte_ordinaire_intact(self):
        for texte in ("rock des années 80", "2:255", "sqrt(2)*3", "fullmetal alchemist", "Asia/Tokyo", "3017620422003"):
            self.assertEqual(anonymat.nettoyer(texte)[0], texte)

    def test_mail_ne_part_pas(self):
        self.appeler("wikipedia_recherche", "contact@exemple.fr transistor", reponse(json_={"pages": [{"title": "T"}]}), anonyme=True)
        self.assertNotIn("exemple", self.faux.urls[0])

    def test_rien_que_du_personnel_rien_d_envoye(self):
        texte = self.appeler("wikipedia_recherche", "contact@exemple.fr", reponse(), anonyme=True)
        self.assertIn("pas envoyée", texte)
        self.assertEqual(self.faux.urls, [])

    def test_service_qui_t_identifie_refuse(self):
        texte = self.appeler("fuite_mail", "moi@exemple.fr", reponse(), anonyme=True)
        self.assertIn("Gemma", texte)
        self.assertEqual(self.faux.urls, [])

    def test_sans_tor_rien_ne_part(self):
        faux = FauxClient(reponse())
        with patch.object(anonymat, "client", return_value=faux), \
                patch.object(anonymat, "assurer_tor", return_value=(False, "Docker ne répond pas")):
            texte = api_connecteur.interroger("wikipedia_recherche", "transistor", anonyme=True)
        self.assertIn("Je n'ai rien envoyé", texte)
        self.assertEqual(faux.urls, [])

    def test_le_curseur_decide(self):
        for cloud, attendu in ((False, True), (True, False)):
            with patch.object(anonymat, "reglage", lambda c, d=None: {"ollama.cerveau_cloud": cloud}.get(c, d)):
                self.assertEqual(anonymat.actif(), attendu)

    def test_client_sans_cookie_ni_environnement(self):
        with anonymat.client(anonyme=False) as client:
            self.assertFalse(client._trust_env)
            self.assertEqual(len(client.cookies), 0)
            self.assertNotIn("jarvis", client.headers["User-Agent"].lower())

    def test_lieu_arrondi(self):
        self.assertEqual(anonymat.arrondir(48.85661), 48.86)


class EchecDitTelQuelTests(unittest.TestCase):
    """L'echec d'un service ne doit jamais laisser le modele improviser une reponse."""

    def test_le_statut_survit_jusqu_au_modele(self):
        import jarvis
        from types import SimpleNamespace
        registre.charger_outils()
        self.addCleanup(jarvis._CONTENU_EXTERNE_TOUR.__setitem__, 0, False)
        bloc = SimpleNamespace(type="tool_use", name="interroger_api", id="t",
                               input={"service": "anime", "recherche": "x"})
        with patch("tools.api_en_ligne.api_connecteur.interroger", return_value=ReponseDirecte("Jikan est en panne.")), \
                patch.object(jarvis, "_hud"):
            resultats = jarvis._executer_outils([bloc])
        self.assertIsInstance(resultats[0]["content"], ReponseDirecte)

    def test_routes_sures_avant_le_jugement_du_modele(self):
        import jarvis
        with patch("core.aiguilleur.choisir") as choisir, patch.object(jarvis, "_hud"), patch.object(jarvis, "dire"), \
                patch("tools.api_en_ligne.api_connecteur.interroger", return_value=ReponseDirecte("En panne.")):
            texte = jarvis.repondre([{"role": "user", "content": "C'est quelle couleur Tempo demain ?"}], silencieux=True)
        choisir.assert_not_called()
        self.assertEqual(texte, "En panne.")

    def test_apres_un_contenu_externe_la_lecture_reste_sans_confirmation(self):
        self.assertFalse(registre.confirmation_requise("repondre_api", True))

    def test_parametres_renommes_par_le_modele(self):
        from tools import api_en_ligne
        with patch.object(api_en_ligne.api_connecteur, "interroger", return_value="ok") as appel:
            api_en_ligne.interroger_api(api="anime", query="naruto")
        appel.assert_called_once_with("anime", "naruto")

    def test_sans_service_le_modele_recommence(self):
        from tools import api_en_ligne
        self.assertNotIsInstance(api_en_ligne.interroger_api(), ReponseDirecte)


class RoutageTests(unittest.TestCase):
    def route(self, phrase):
        from tools import api_en_ligne
        with patch.object(api_en_ligne, "reglage", lambda c, d=None: {"meteo.ville": "Nantes"}.get(c, d)):
            resultat = api_en_ligne.router_api(phrase)
        return resultat and (resultat[1]["service"], resultat[1]["recherche"])

    def test_questions_directes(self):
        cas = {"C'est quelle couleur Tempo demain ?": ("tempo_demain", ""),
               "On est quel jour Tempo aujourd'hui ?": ("tempo", ""),
               "Combien vaut un euro en dollars ?": ("change", "EUR"),
               "Combien coûte le jeu Portal en ce moment ?": ("jeu_prix", "portal"),
               "Combien vaut un dollar en euros ?": ("change", "USD"),
               "Quand est la prochaine course de F1 ?": ("f1", ""),
               "Y a-t-il des jeux offerts en ce moment ?": ("jeux_gratuits", ""),
               "Quelle est la qualité de l'air à Lyon ?": ("air", "Lyon"),
               "Quelle est la qualité de l'air ?": ("air", "Nantes"),
               "Quels sont les prochains jours fériés ?": ("feries", ""),
               "C'est quoi le SIREN d'Airbus ?": ("entreprise", "airbus"),
               "Quelles publications sur le transfert d'énergie sans fil ?": ("science", "transfert d'energie sans fil")}
        for phrase, attendu in cas.items():
            with self.subTest(phrase=phrase):
                self.assertEqual(self.route(phrase), attendu)

    def test_ne_vole_pas_le_reste(self):
        for phrase in ("Mets de la musique", "Quelle heure est-il ?", "Explique-moi comment marche une fusée",
                       "Le tempo de cette chanson est rapide", "Écris un article sur les chats"):
            with self.subTest(phrase=phrase):
                self.assertIsNone(self.route(phrase))

    def test_reformulation_impossible_garde_les_donnees(self):
        from tools import api_en_ligne
        with patch.object(api_en_ligne.api_connecteur, "interroger", return_value="libCouleur : Bleu"), \
                patch.object(api_en_ligne, "_reformuler", return_value=""):
            self.assertIn("Bleu", api_en_ligne.repondre_api("tempo"))


class WebTests(unittest.TestCase):
    def test_recherche_web_refusee_sans_tor(self):
        from tools import web
        with patch.object(anonymat, "actif", return_value=True), \
                patch.object(anonymat, "assurer_tor", return_value=(False, "Docker ne répond pas")):
            self.assertIn("rien envoyé", web.chercher_web("transistor"))


if __name__ == "__main__":
    unittest.main()
