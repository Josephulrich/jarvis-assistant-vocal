"""Assistant du quotidien : localisation courante (sans ville par defaut) et recherche web.

    localisation()            -> {"ville", "rayon", "maj"} ou None (jamais de valeur inventee)
    definir(ville, rayon)     -> enregistre (donnees/quotidien.json, jamais versionne)
    a_confirmer()             -> True si la localisation date de plus de quotidien.validite_jours
    extraire_lieu(phrase)     -> (ville, rayon) dits dans une phrase (« je suis a Lyon, 5 km »)
    chercher_web(requete)     -> [{"titre", "url", "extrait", "site"}] (DuckDuckGo, pas de scraping)
"""
import json
import logging
import re
import time
from pathlib import Path
from urllib.parse import urlparse

from core.config import reglage
from core.util import sans_accents

LOG = logging.getLogger("jarvis.quotidien")

FICHIER = Path(__file__).resolve().parent.parent / "donnees" / "quotidien.json"


# ------------------------------------------------------------------ localisation courante

def _lire():
    try:
        return json.loads(FICHIER.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def localisation():
    """La localisation courante, ou None : AUCUNE ville par defaut."""
    donnees = _lire()
    return donnees if donnees.get("ville") else None


def definir(ville=None, rayon=None):
    """Met a jour la ville et/ou le rayon (le reste est garde)."""
    donnees = _lire()
    if ville:
        if ville != donnees.get("ville"):
            donnees["rayon"] = ""                 # nouvelle ville : l'ancien rayon ne vaut plus
        donnees["ville"] = ville
    if rayon:
        donnees["rayon"] = rayon
    donnees["maj"] = time.time()
    FICHIER.parent.mkdir(parents=True, exist_ok=True)
    FICHIER.write_text(json.dumps(donnees, ensure_ascii=False, indent=1), encoding="utf-8")
    LOG.info("quotidien: localisation courante mise a jour")
    return donnees


def oublier():
    try:
        FICHIER.unlink()
    except OSError:
        pass


def a_confirmer():
    """Vrai si la localisation est trop ancienne pour etre supposee (je voyage souvent)."""
    loc = localisation()
    jours = float(reglage("quotidien.validite_jours", 3) or 3)
    return bool(loc) and time.time() - float(loc.get("maj") or 0) > jours * 86400


def decrire(loc=None):
    loc = loc or localisation() or {}
    if not loc.get("ville"):
        return ""
    return loc["ville"] + (f" ({loc['rayon']})" if loc.get("rayon") else "")


# ------------------------------------------------------------------ comprendre « ou »

_RAYONS = (
    (r"\b(\d+(?:[.,]\d+)?)\s*(?:km|kilometres?|kilomètres?)\b", lambda m: f"{m.group(1).replace(',', '.')} km"),
    (r"\b(\d+)\s*(?:m|metres?|mètres?)\b", lambda m: f"{m.group(1)} m"),
    (r"\b(?:mon |le |du |dans le |dans mon )?quartier\b", lambda m: "quartier"),
    (r"\b(?:toute la ville|ville entiere|ville entière|toute la commune|partout en ville)\b",
     lambda m: "ville entiere"),
    (r"\b(?:a pied|à pied|a cote|à côté|tout pres|tout près|pas loin)\b", lambda m: "1 km"),
    (r"\b(?:en voiture|aux alentours|dans les environs|autour)\b", lambda m: "15 km"),
)
# Mots qui suivent la ville dans une phrase (« je suis a Lyon maintenant »).
_FIN_VILLE = re.compile(r"\s+(?:maintenant|actuellement|depuis|pour|cette|ce|aujourd|et|dans|avec|"
                        r"rayon|a\s+\d|à\s+\d|,|\.|$).*", re.I)
_NON_VILLES = {"la maison", "maison", "le travail", "travail", "moi", "chez moi", "l'ecole",
               "l'école", "la fac", "pied", "côté", "cote"}


def extraire_rayon(phrase):
    texte = str(phrase or "")
    for motif, valeur in _RAYONS:
        m = re.search(motif, texte, re.I)
        if m:
            return valeur(m)
    return ""


def extraire_ville(phrase):
    """La ville dite (« je suis a Saint-Étienne maintenant » -> « Saint-Étienne »), ou ""."""
    texte = str(phrase or "").strip()
    m = re.search(r"\b(?:je suis|on est|nous sommes|je me trouve|je vis|j'habite|j habite|"
                  r"je loge|je suis arrive|je suis arrivé|je suis de retour|je suis en voyage)"
                  r"(?:\s+(?:maintenant|actuellement|desormais|désormais|en ce moment))?"
                  r"\s+(?:a|à|au|aux|en|sur|dans|vers|pres de|près de)\s+(.+)", texte, re.I)
    if not m:
        m = re.search(r"\b(?:ma (?:ville|localisation|position) (?:est|c'est)|change (?:ma ville|de ville) "
                      r"pour|je cherche (?:a|à|au|en|sur|dans)|(?:^|\s)(?:a|à|au|en|sur|dans|vers))\s+"
                      r"([A-ZÀ-Ý][^,.]+)", texte)
    if not m:
        # Reponse courte a « dans quelle ville ? » : « Lyon », « Lyon, 3 km ».
        court = re.split(r"[,.]| dans | rayon", texte, maxsplit=1)[0].strip()
        if court and len(court.split()) <= 4 and court[0].isupper():
            m = re.match(r"(.+)", court)
    if not m:
        return ""
    ville = re.split(r"\s*[,;.!?]", m.group(1), maxsplit=1)[0]
    # « en Belgique a Bruxelles » : la ville la plus precise (apres le dernier « a »).
    ville = re.split(r"\s+(?:a|à|au)\s+", ville, flags=re.I)[-1]
    ville = _FIN_VILLE.sub("", ville).strip(" ,.;!?'\"")
    ville = re.sub(r"\s+(?:dans|avec|pour|et)\b.*$", "", ville, flags=re.I).strip()
    if not ville or ville.lower() in _NON_VILLES or len(ville) > 40 or re.fullmatch(r"[\d\s.,]+", ville):
        return ""
    return " ".join(w if w[:1].isupper() or w.lower() in ("de", "du", "la", "le", "les", "sur", "en")
                    else w.capitalize() for w in ville.split())


# ------------------------------------------------------------------ recherche web

def site(url):
    hote = urlparse(url).netloc.lower()
    return hote[4:] if hote.startswith("www.") else hote


def chercher_web(requete, maximum=8):
    """Resultats DuckDuckGo (titre, lien, extrait). Leve RuntimeError si indisponible :
    jamais de resultat invente."""
    try:
        from ddgs import DDGS
    except ImportError:
        try:
            from duckduckgo_search import DDGS
        except ImportError:
            raise RuntimeError("la recherche web n'est pas installee") from None
    try:
        with DDGS() as moteur:
            bruts = list(moteur.text(requete, region="fr-fr", max_results=maximum) or [])
    except Exception as e:
        raise RuntimeError(f"la recherche web a echoue ({type(e).__name__})") from None
    resultats, vus = [], set()
    for r in bruts:
        url = str(r.get("href") or r.get("url") or "")
        if not url.startswith("http") or url in vus:
            continue
        vus.add(url)
        resultats.append({"titre": str(r.get("title") or "").strip()[:160], "url": url,
                          "extrait": " ".join(str(r.get("body") or "").split())[:400],
                          "site": site(url)})
    LOG.info("quotidien: %r -> %d resultat(s)", requete, len(resultats))
    return resultats


def prix_dans(texte):
    """Prix ecrits dans un extrait (« 39,99 € », « 120 euros ») -> [39.99, 120.0]."""
    prix = []
    for m in re.finditer(r"(\d{1,5}(?:[ .]\d{3})*(?:[.,]\d{1,2})?)\s?(?:€|eur\b|euros?\b)", str(texte), re.I):
        try:
            prix.append(float(m.group(1).replace(" ", "").replace(".", "").replace(",", ".")
                              if re.search(r"\d\.\d{3}", m.group(1)) else
                              m.group(1).replace(" ", "").replace(",", ".")))
        except ValueError:
            continue
    return [p for p in prix if 0 < p < 100000]


def normaliser(texte):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", sans_accents(str(texte or "").lower())).split())
