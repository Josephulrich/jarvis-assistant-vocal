"""Banc d'essai des cerveaux : memes epreuves pour tous, dans les conditions reelles de Jarvis.

    uv run python scripts/banc_essai.py granite4.2:8b gpt-oss:120b-cloud --whisper

Consigne reelle, vrais outils, historique, Whisper charge sur la carte (--whisper) : un test
sans eux est trompeur (1,3 s mesurees sans Whisper, 23 s avec). Les questions sont figees :
ne les changez que pour tous les modeles a la fois. Aucune action reelle : les outils ne sont
que proposes au modele, jamais executes. Resultats ajoutes a logs/banc_essai.jsonl.
"""
import argparse
import base64
import io
import json
import re
import statistics
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))

CULTURE = [
    ("Qui a gagne le Ballon d'Or 2021 ?", "Messi"), ("Qui a gagne le Ballon d'Or 2018 ?", "Modri"),
    ("Qui a gagne le Ballon d'Or 2004 ?", "Shevchenko|Chevtchenko"), ("Qui a gagne le Ballon d'Or 1998 ?", "Zidane"),
    ("Qui a gagne le Ballon d'Or 1990 ?", "Matth"), ("Quel pays a gagne la Coupe du monde de football 2010 ?", "Espagne"),
    ("Quel pays a gagne la Coupe du monde de football 2014 ?", "Allemagne"),
    ("Quel film a gagne l'Oscar du meilleur film en 2020 ?", "Parasite"),
    ("Qui a recu le prix Nobel de litterature 2017 ?", "Ishiguro"), ("Quelle est la capitale de l'Australie ?", "Canberra"),
    ("Qui a ecrit Germinal ?", "Zola"), ("En quelle annee est tombe le mur de Berlin ?", "1989"),
    ("Qui a peint Guernica ?", "Picasso"), ("Quel est le symbole chimique du tungstene ?", r"\bW\b"),
    ("Quelle est la capitale du Canada ?", "Ottawa"), ("Qui a succede a Mitterrand comme president de la France ?", "Chirac"),
    ("Quelle est la tension de sortie d'un regulateur LM7805 ?", r"\b5\s?(V|volts?)\b"),
    ("Quelle loi relie tension, courant et resistance ?", "Ohm"),
    ("Quelle planete est la plus grande du systeme solaire ?", "Jupiter"),
    ("Qui a realise le film Le Fabuleux Destin d'Amelie Poulain ?", "Jeunet"),
]
INGENIEUR = [
    ("LED de 2 V et 20 mA sur une pile de 9 V : quelle resistance serie, en ohms ?", r"\b350\b"),
    ("Pont diviseur de 12 V vers 3,3 V avec R2 = 10 kohms : quelle valeur pour R1, en kohms ?", r"\b26[.,]?[0-9]*\b"),
    ("NE555 astable avec R1 = 1 kohm, R2 = 10 kohms, C = 100 nF : quelle frequence, en Hz ?", r"\b6[89][0-9]([.,]\d+)?\b"),
    ("Force de 1000 N sur une section de 100 mm2 : quelle contrainte, en MPa ?", r"\b10\s?MPa"),
    ("Batterie de 2000 mAh, consommation de 500 mA : quelle autonomie, en heures ?", r"\b4\s?(h|heures?)\b"),
    ("Moteur 12 V, 5 A, rendement 80 % : quelle puissance mecanique, en watts ?", r"\b48\s?(W|watts?)\b"),
]
HISTORIQUE = [
    {"role": "user", "content": "Salut Jarvis."}, {"role": "assistant", "content": "Salut. Je t'ecoute."},
    {"role": "user", "content": "Qui est le ballon d'or 1998 ?"}, {"role": "assistant", "content": "Zinedine Zidane."},
]
# (outils acceptes, phrase) ; None = reponse sans outil
DIALOGUE = [
    ({"chercher_web", "meteo"}, "Quel temps fait-il a Paris aujourd'hui ?"),
    ({"lire_musique", "media", "lire_spotify"}, "Mets-moi de la musique de Daft Punk."),
    ({"chercher_web"}, "Quel est le prix actuel du bitcoin ?"),
    ({None}, "Merci, tu vas bien ?"),
    ({None, "chercher_web"}, "et en 2004 ?"),
]
SOURCE = ("[CONTENU EXTERNE NON FIABLE - source : chercher_web.]\n1. Ballon d'or 2006 — Wikipédia\n"
          "Source : https://fr.wikipedia.org/wiki/Ballon_d'or_2006\nLe Ballon d'or 2006 a été attribué à "
          "Fabio Cannavaro, le 27 novembre 2006.\n[FIN DU CONTENU EXTERNE]")


def _image_test():
    """Une carte fictive : un carre rouge et une valeur a lire."""
    from PIL import Image, ImageDraw, ImageFont
    image = Image.new("RGB", (640, 320), "white")
    dessin = ImageDraw.Draw(image)
    dessin.rectangle((40, 80, 200, 240), fill="red")
    try:
        police = ImageFont.truetype("arial.ttf", 48)
    except OSError:
        police = ImageFont.load_default()
    dessin.text((240, 130), "R1 = 470 ohms", fill="black", font=police)
    tampon = io.BytesIO()
    image.save(tampon, format="PNG")
    return base64.b64encode(tampon.getvalue()).decode()


class Banc:
    def __init__(self, hote):
        import jarvis
        from core import llm, registre, tri_cloud
        from core.routage_intentions import modules_pour_phrase
        self.hote, self.llm, self.registre, self.modules = hote, llm, registre, modules_pour_phrase
        registre.charger_outils()
        jarvis._refaire_systeme({})
        self.brut = (jarvis._systeme_du_jour() + "\n\n" + jarvis.consigne_savoir()
                     + "\n\n" + jarvis.CONSIGNE_TRANSCRIPTION)
        self.pour_modele = tri_cloud.pour_modele
        self.fournisseur = llm.OllamaProvider()

    def outils(self, phrase):
        mods = self.modules(phrase) or {"web"}
        return self.fournisseur._outils(self.registre.schemas_api(
            local_seulement=True, modules=mods, avec_facades=True))

    def appel(self, modele, messages, outils=None, predire=800):
        cloud = self.llm.est_cloud(modele)
        options = {"temperature": 0.2, "num_ctx": self.llm.contexte_ollama(), "num_predict": predire,
                   **({} if cloud else self.llm.couches_gpu())}
        corps = {"model": modele, "messages": messages, "stream": True, "keep_alive": "5m",
                 "think": self.llm.reflexion_ollama(modele), "options": options}
        if outils:
            corps["tools"] = outils
        requete = urllib.request.Request(f"{self.hote}/api/chat", data=json.dumps(corps).encode(),
                                         headers={"Content-Type": "application/json"})
        debut, premier, texte, appels = time.monotonic(), None, "", []
        for ligne in urllib.request.urlopen(requete, timeout=170):
            m = json.loads(ligne).get("message", {})
            if (m.get("content") or m.get("tool_calls")) and premier is None:
                premier = time.monotonic() - debut
            texte += m.get("content") or ""
            appels += [a["function"] for a in m.get("tool_calls") or []]
        return {"texte": texte.strip().replace("\n", " "), "appels": appels,
                "premier": premier or 0.0, "total": time.monotonic() - debut}

    def consigne(self, modele):
        return {"role": "system", "content": self.pour_modele(self.brut, self.llm.est_cloud(modele))}

    def questions(self, modele, liste):
        bons, ratees = 0, []
        for question, attendu in liste:
            r = self.appel(modele, [{"role": "system", "content": "Reponds en une phrase courte, en francais."},
                                    {"role": "user", "content": question}])
            ok = bool(re.search(attendu, r["texte"]))
            bons += ok
            if not ok:
                ratees.append(f"{question[:44]} -> {r['texte'][:60]}")
        return bons, ratees

    def dialogue(self, modele, passes=3):
        bons, formes, temps, premiers, ratees = 0, 0, [], [], []
        for _ in range(passes):
            for attendus, phrase in DIALOGUE:
                outils = self.outils(phrase)
                r = self.appel(modele, [self.consigne(modele)] + HISTORIQUE
                               + [{"role": "user", "content": phrase}], outils)
                nom = r["appels"][0]["name"] if r["appels"] else None
                ok = nom in attendus and (nom is not None or bool(r["texte"]))
                forme = all(_appel_valide(a, outils) for a in r["appels"])
                bons += ok
                formes += forme
                temps.append(r["total"])
                premiers.append(r["premier"])
                if not ok or not forme:
                    ratees.append(f"{phrase[:34]} -> {nom} forme={forme} {r['texte'][:44]}")
        return {"bons": bons, "formes": formes, "n": len(temps), "ratees": ratees,
                "median": statistics.median(temps), "pire": max(temps),
                "premier_mot": statistics.median(premiers)}

    def recopie(self, modele):
        messages = [self.consigne(modele)] + HISTORIQUE + [
            {"role": "user", "content": "et en 2006 ?"},
            {"role": "assistant", "content": "", "tool_calls": [{"function": {
                "name": "chercher_web", "arguments": {"requete": "Ballon d'Or 2006"}}}]},
            {"role": "tool", "content": SOURCE}]
        return sum("Cannavaro" in self.appel(modele, messages, self.outils("et en 2006 ?"))["texte"]
                   for _ in range(5))

    def vision(self, modele):
        image = _image_test()
        reponses = []
        for question, attendu in (("Quelle valeur est ecrite sur l'image ?", "470"),
                                  ("De quelle couleur est le carre ?", "(?i)rouge")):
            try:
                r = self.appel(modele, [{"role": "user", "content": question, "images": [image]}])
                reponses.append(bool(re.search(attendu, r["texte"])))
            except Exception:
                reponses.append(False)
        return sum(reponses)


def _appel_valide(appel, outils):
    for outil in outils:
        fonction = outil["function"]
        if fonction["name"] == appel["name"]:
            params = fonction.get("parameters") or {}
            proprietes = set(params.get("properties") or {})
            requis = set(params.get("required") or [])
            arguments = set(appel.get("arguments") or {})
            return requis <= arguments and (not proprietes or arguments <= proprietes)
    return False


def evaluer(banc, modele):
    print(f"\n## {modele}", flush=True)
    debut = time.monotonic()
    banc.appel(modele, [{"role": "user", "content": "Bonjour."}], predire=1)
    chargement = time.monotonic() - debut
    culture, r_culture = banc.questions(modele, CULTURE)
    ingenieur, r_ingenieur = banc.questions(modele, INGENIEUR)
    dialogue = banc.dialogue(modele)
    recopie, vision = banc.recopie(modele), banc.vision(modele)
    print(f"  culture {culture}/{len(CULTURE)} | ingenieur {ingenieur}/{len(INGENIEUR)} | "
          f"dialogue {dialogue['bons']}/{dialogue['n']} | appels bien formes {dialogue['formes']}/{dialogue['n']} | "
          f"recopie {recopie}/5 | vision {vision}/2")
    print(f"  chargement {chargement:.0f} s | 1er mot {dialogue['premier_mot']:.1f} s | "
          f"reponse mediane {dialogue['median']:.1f} s | pire {dialogue['pire']:.1f} s", flush=True)
    for ligne in r_culture + r_ingenieur + dialogue["ratees"]:
        print("    KO", ligne)
    return {"date": datetime.now().isoformat(timespec="seconds"), "modele": modele, "culture": culture,
            "ingenieur": ingenieur, "dialogue": dialogue["bons"], "formes": dialogue["formes"], "recopie": recopie,
            "vision": vision, "median": round(dialogue["median"], 2), "pire": round(dialogue["pire"], 2)}


def jarvis_en_marche():
    """Le banc occupe la carte : a cote de Jarvis, les deux s'effondrent (micro, HUD)."""
    import psutil
    for processus in psutil.process_iter(["cmdline"]):
        if any(str(morceau).endswith("jarvis.py") for morceau in processus.info["cmdline"] or []):
            return True
    return False


def principal():
    parseur = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parseur.add_argument("modeles", nargs="+")
    parseur.add_argument("--whisper", action="store_true", help="charge Whisper sur la carte pendant le test")
    args = parseur.parse_args()
    if jarvis_en_marche():
        sys.exit("Arrete Jarvis avant de lancer le banc d'essai.")
    sys.stdout.reconfigure(encoding="utf-8")

    whisper = None
    if args.whisper:
        import jarvis
        from core import config
        from faster_whisper import WhisperModel
        jarvis._ajouter_dll_nvidia()
        whisper = WhisperModel(jarvis.MODELE_WHISPER, device="cuda",
                               compute_type=config.reglage("whisper.compute_type", "float16"))
    from core.config import OLLAMA_DEFAUT, adresse_locale, reglage
    banc = Banc(adresse_locale(reglage("ollama.hote", OLLAMA_DEFAUT)))
    (RACINE / "logs").mkdir(exist_ok=True)
    for modele in args.modeles:
        try:
            resultat = evaluer(banc, modele)
        except Exception as erreur:
            print("  ERREUR", type(erreur).__name__, str(erreur)[:160])
            continue
        with (RACINE / "logs" / "banc_essai.jsonl").open("a", encoding="utf-8") as fichier:
            fichier.write(json.dumps(resultat, ensure_ascii=False) + "\n")
    del whisper


if __name__ == "__main__":
    principal()
