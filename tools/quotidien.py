"""Assistant personnel du quotidien : cuisine, courses, shopping, lieux (recherche web).

Ton chaleureux et oriente conseil : Jarvis discute, explique, pese le pour et le contre,
pose une question pour affiner et laisse decider. Il s'appuie sur la recherche web
(DuckDuckGo, pas de scraping de sites marchands) et dit quand une info n'est pas fiable.

Localisation : AUCUNE ville par defaut (core/quotidien.py). « je suis a Lyon maintenant »
la met a jour. Sans localisation connue (ou trop ancienne), une recherche de lieu ou
de produit pres de moi est MISE EN ATTENTE et Jarvis demande « Tu cherches dans quelle
ville, et dans quel rayon ? » ; la reponse relance la recherche.

A voix haute : les noms, jamais les adresses web ; les liens cliquables sont dans la vue
« Quotidien » du HUD (web/hud_quotidien.html, /quotidien) et dans la console.
"""
import logging
import re
import threading
import time

from core import quotidien as q
from core.registre import outil
from core.util import sans_accents
from tools.lecteur import console

LOG = logging.getLogger("jarvis.quotidien")

_ATTENTE = {"outil": "", "args": {}, "t": 0.0}       # recherche en attente de la localisation
DELAI_ATTENTE = 300
_VERROU = threading.Lock()
_VUE = {"version": 0, "statut": "vide", "type": "", "question": "", "lieu": "", "reponse": "",
        "sources": [], "prix": [], "t_vue": 0.0}

QUESTION_LIEU = ("Tu cherches dans quelle ville, et dans quel rayon ? Ton quartier, toute la "
                 "ville, ou un nombre de kilometres.")

_SYSTEME = (
    "Tu es Jarvis, l'assistant personnel de Joseph pour le quotidien (cuisine, courses, "
    "shopping, sorties). Tu parles comme un ami attentionne et de bon conseil, en francais, a "
    "l'oral : phrases naturelles, PAS de liste a puces, PAS de markdown, PAS d'adresse web "
    "(les liens sont affiches a l'ecran ; cite les sources par leur nom de site). 5 a 9 phrases. "
    "Ne salue pas (pas de « Salut Joseph ») : entre directement dans le sujet.\n"
    "- Appuie-toi UNIQUEMENT sur les resultats de recherche fournis pour les faits (noms, "
    "adresses, prix, avis). Cite chaque lieu, magasin ou produit EXACTEMENT comme il est ecrit "
    "dans les resultats ; n'en invente aucun, n'invente ni adresse ni anecdote. Pour une "
    "recette, tu peux aussi utiliser tes connaissances de cuisine.\n"
    "- Propose 2 ou 3 options, explique pourquoi, pese le pour et le contre (qualite, prix, "
    "distance, temps), puis laisse Joseph decider.\n"
    "- Prix : donne une fourchette d'apres les extraits et dis que le prix exact est a "
    "verifier sur le lien ; ne pretends JAMAIS connaitre le prix en temps reel. Lieux : "
    "horaires et stocks a verifier. Distances : tu ne les connais pas precisement, dis-le si "
    "le rayon compte.\n"
    "- Ne cite un produit que s'il correspond VRAIMENT a la demande (un robot patissier n'est "
    "pas une friteuse) ; ignore les resultats hors sujet.\n"
    "- Si les resultats sont pauvres ou peu fiables, dis-le franchement.\n"
    "- Termine par UNE question utile pour affiner (budget, gout, distance, occasion...).")


# ------------------------------------------------------------------ vue HUD

def etat_public():
    _VUE["t_vue"] = time.time()
    with _VERROU:
        return {k: v for k, v in _VUE.items() if k != "t_vue"}


def _maj(**champs):
    with _VERROU:
        _VUE.update(champs)
        _VUE["version"] += 1


def _url_vue():
    try:
        import hud
        return f"http://127.0.0.1:{hud.PORT}/quotidien"
    except Exception:
        return "http://127.0.0.1:8770/quotidien"


def ouvrir_vue():
    """Ouvre la vue Quotidien du HUD, sauf si elle est deja ouverte."""
    from core.config import reglage
    if not reglage("quotidien.afficher_liens", True) or time.time() - _VUE["t_vue"] < 3:
        return
    try:
        import subprocess
        import webbrowser
        import hud
        if hud._SERVEUR is None:
            hud.demarrer(ouvrir=False)
        if hud.afficher_dans_hud("quotidien"):  # fenetre holographique du HUD Stark
            return
        exe = hud._navigateur_application()
        if exe:
            subprocess.Popen([exe, f"--app={_url_vue()}", "--window-size=900,900"], close_fds=True)
        else:
            webbrowser.open(_url_vue())
    except Exception:
        LOG.exception("quotidien: ouverture de la vue")


# ------------------------------------------------------------------ outils internes

def _demander_lieu(outil_nom, args, rayon_requis=True):
    """None si la localisation est utilisable ; sinon la question a poser (et la
    recherche est mise en attente)."""
    loc = q.localisation()
    question = None
    if loc is None:
        question = QUESTION_LIEU
    elif q.a_confirmer():
        question = (f"La derniere fois, tu etais a {loc['ville']}. Tu y es toujours ? Sinon dis-moi "
                    "ou tu es, et dans quel rayon je cherche.")
    elif rayon_requis and not loc.get("rayon") and not args.get("rayon"):
        question = (f"Je cherche autour de {loc['ville']} : dans ton quartier, dans toute la ville, "
                    "ou dans un rayon de combien de kilometres ?")
    if question:
        _ATTENTE.update(outil=outil_nom, args=dict(args), t=time.time())
        console(f"QUOTIDIEN : localisation demandee avant « {outil_nom} »")
    return question


def _chercher(requetes, maximum=8):
    """Resultats fusionnes de plusieurs recherches web (sans doublon). Leve RuntimeError."""
    vus, resultats, erreurs = set(), [], []
    for requete in requetes:
        try:
            for r in q.chercher_web(requete, maximum):
                if r["url"] not in vus:
                    vus.add(r["url"])
                    resultats.append(r)
        except RuntimeError as e:
            erreurs.append(str(e))
    if not resultats and erreurs:
        raise RuntimeError(erreurs[0])
    return resultats[:maximum + 4]


def _composer(type_demande, demande, resultats, contexte):
    """Reponse conseil par le modele, a partir des resultats numerotes."""
    from tools.fichiers import _demander_modele
    blocs = [f"[{i}] {r['site']} — {r['titre']}\n{r['extrait']}" for i, r in enumerate(resultats, 1)]
    contenu = (f"Type de demande : {type_demande}\nDemande de Joseph : {demande}\n{contexte}\n\n"
               "Resultats de recherche web :\n" + ("\n\n".join(blocs) or "(aucun resultat)"))
    texte = _demander_modele(_SYSTEME, contenu)
    texte = re.sub(r"https?://\S+|www\.\S+", "", texte)                 # jamais lu a voix haute
    texte = re.sub(r"\[\d+\]", "", texte)
    texte = re.sub(r"\s{2,}", " ", texte).strip()
    douteux = noms_non_sources(texte, resultats)
    if douteux:
        console("QUOTIDIEN : noms absents des sources : " + ", ".join(douteux))
        texte += (" Attention, je n'ai pas retrouve " + ", ".join(f"« {n} »" for n in douteux[:3])
                  + " dans les resultats : c'est peut-etre une erreur de ma part, verifie.")
    return texte


def noms_non_sources(texte, resultats):
    """Noms propres de la reponse (entre guillemets, ou suites de Majuscules) absents de
    tous les resultats de recherche : probablement inventes par le modele."""
    sources = q.normaliser(" ".join(r["titre"] + " " + r["extrait"] + " " + r["site"] for r in resultats))
    candidats = re.findall(r"[«\"“]\s*([^»\"”]{3,40}?)\s*[»\"”]", texte)
    candidats += re.findall(r"\b((?:[A-ZÀ-Ý][\w'’\-]+\s){1,3}[A-ZÀ-Ý][\w'’\-]+)\b", texte)
    connus = {"Joseph", "Jarvis"}
    douteux = []
    for nom in candidats:
        mots = [m for m in q.normaliser(nom).split() if len(m) > 2]
        if not mots or nom in connus or nom in douteux:
            continue
        if not all(m in sources for m in mots):
            douteux.append(nom.strip())
    return douteux


def _repondre(type_demande, demande, requetes, contexte, lieu=""):
    """Recherche + reponse + vue HUD + console. Honnete en cas d'echec."""
    _maj(statut="recherche", type=type_demande, question=demande, lieu=lieu, reponse="",
         sources=[], prix=[])
    ouvrir_vue()
    console(f"QUOTIDIEN ({type_demande}) : recherches web : " + " | ".join(requetes))
    try:
        resultats = _chercher(requetes)
    except RuntimeError as e:
        message = f"Je n'ai pas pu chercher sur le web : {e}. Je ne veux pas te repondre au hasard."
        _maj(statut="erreur", reponse=message)
        return message
    for r in resultats:
        console(f"  - {r['site']} : {r['titre']} -> {r['url']}")
    prix = sorted({p for r in resultats for p in q.prix_dans(r["titre"] + " " + r["extrait"])})
    if type_demande == "produit" and prix:
        contexte += (f"\nPrix reperes dans les extraits (indicatifs, peut-etre anciens ou "
                     f"promotionnels) : de {prix[0]:g} a {prix[-1]:g} euros.")
    if not resultats:
        contexte += "\nLa recherche n'a rien donne : dis-le simplement et propose de reformuler."
    try:
        reponse = _composer(type_demande, demande, resultats, contexte)
    except Exception as e:
        LOG.exception("quotidien: composition")
        reponse = ("J'ai trouve des resultats mais le modele ne repond pas. Les liens sont a "
                   f"l'ecran. ({e})")
    if not reponse:
        reponse = "Je n'ai rien de fiable a te dire sur ce point ; les liens trouves sont a l'ecran."
    _maj(statut="pret", reponse=reponse, sources=resultats, prix=prix[:2] if len(prix) < 2 else [prix[0], prix[-1]])
    console(f"QUOTIDIEN : {len(resultats)} source(s), liens dans la vue {_url_vue()}")
    if resultats:
        reponse += " Les liens sont a l'ecran."
    return reponse


def _lieu_pour(args):
    """(ville, rayon) de la recherche : ceux dits pour cette demande, sinon la localisation."""
    loc = q.localisation() or {}
    return (args.get("ville") or loc.get("ville", ""), args.get("rayon") or loc.get("rayon", ""))


# ------------------------------------------------------------------ outils vocaux

@outil(
    nom="definir_localisation",
    description="Met a jour la localisation courante de l'utilisateur (il voyage souvent) : "
                "ville et rayon de recherche. Pour 'je suis a Lyon maintenant', 'je suis arrive "
                "a Bordeaux', 'cherche dans un rayon de 5 km', ou la reponse a « dans quelle ville "
                "et quel rayon ? ». Relance la recherche qui attendait cette information.",
    parametres={
        "type": "object",
        "properties": {
            "ville": {"type": "string", "description": "La ville (vide si seul le rayon change)."},
            "rayon": {"type": "string", "description": "quartier, ville entiere, ou « 5 km »."},
        },
    },
    lent=True,
    phrase_attente="C'est note.",
    final=True,
)
def definir_localisation(ville: str = "", rayon: str = "", confirme: bool = False, **autres) -> str:
    ville, rayon = str(ville or "").strip(), str(rayon or "").strip()
    if not ville and not rayon and not confirme:
        return QUESTION_LIEU
    if not ville and q.localisation() is None:
        return "Dans quelle ville es-tu ?"
    loc = q.definir(ville or None, rayon or None)
    console(f"LOCALISATION COURANTE : {q.decrire(loc)}")
    message = (f"C'est note, tu es a {loc['ville']}" + (f", je cherche dans un rayon : {loc['rayon']}"
                                                        if loc.get("rayon") else "") + ".")
    if _ATTENTE["outil"] and time.time() - _ATTENTE["t"] < DELAI_ATTENTE:
        outil_nom, args = _ATTENTE["outil"], dict(_ATTENTE["args"])
        _ATTENTE.update(outil="", args={}, t=0.0)
        suite = {"chercher_lieu": chercher_lieu, "chercher_produit": chercher_produit,
                 "proposer_recette": proposer_recette}[outil_nom](**args)
        return message + " " + suite
    return message


@outil(
    nom="ma_localisation",
    description="Dit quelle est la localisation courante retenue (ville, rayon). Pour 'ou "
                "suis-je pour toi', 'quelle ville tu as retenue'.",
    final=True,
)
def ma_localisation() -> str:
    loc = q.localisation()
    if loc is None:
        return "Je ne connais pas ta localisation actuelle. Dis-moi par exemple « je suis a Lyon maintenant »."
    jours = (time.time() - float(loc.get("maj") or 0)) / 86400
    depuis = "aujourd'hui" if jours < 1 else f"il y a {int(jours)} jour{'s' if jours >= 2 else ''}"
    return (f"Pour moi, tu es a {loc['ville']}" + (f", rayon : {loc['rayon']}" if loc.get("rayon") else "")
            + f" (note {depuis}).")


@outil(
    nom="chercher_lieu",
    description="Trouve des LIEUX autour de la localisation courante (restaurant, boulangerie, "
                "pharmacie, marche, boutique, coiffeur, parc...) par recherche web, avec adresses "
                "et liens, et conseille. Pour 'trouve-moi un bon restaurant japonais', 'une "
                "pharmacie pres de moi', 'ou boire un cafe sympa'. Demande la ville et le rayon "
                "s'ils ne sont pas connus.",
    parametres={
        "type": "object",
        "properties": {
            "besoin": {"type": "string", "description": "Ce qui est cherche, avec les envies."},
            "ville": {"type": "string", "description": "Ville precisee pour CETTE demande (sinon : localisation courante)."},
            "rayon": {"type": "string", "description": "quartier, ville entiere, ou « 3 km »."},
        },
        "required": ["besoin"],
    },
    lent=True,
    phrase_attente="Je regarde ce qu'il y a autour de toi.",
    final=True,
    affichage="toujours",
)
def chercher_lieu(besoin: str = "", ville: str = "", rayon: str = "", **autres) -> str:
    args = {"besoin": besoin, "ville": ville, "rayon": rayon}
    if not ville:
        question = _demander_lieu("chercher_lieu", args)
        if question:
            return question
    ville, rayon = _lieu_pour(args)
    sujet = _sujet(besoin)
    requetes = [f"{sujet} {ville}", f"meilleur {sujet} {ville} avis adresse"]
    contexte = (f"Localisation : {ville}, rayon : {rayon or 'non precise'}. Donne les adresses "
                "quand les extraits les donnent ; precise que les horaires sont a verifier.")
    return _repondre("lieu", besoin, requetes, contexte, f"{ville} ({rayon})" if rayon else ville)


@outil(
    nom="chercher_produit",
    description="COURSES ET SHOPPING : cherche ou acheter un produit, compare les options, "
                "donne une fourchette de prix (indicative, a verifier sur les liens) et "
                "privilegie le rapport qualite-prix. Pour 'je cherche un robot patissier pas "
                "cher', 'ou acheter des chaussures de trail', 'compare les aspirateurs sans fil'. "
                "pres_de_moi=true pour un magasin autour de la localisation courante.",
    parametres={
        "type": "object",
        "properties": {
            "produit": {"type": "string", "description": "Le produit, avec les criteres dits."},
            "budget": {"type": "string", "description": "Budget s'il est dit."},
            "pres_de_moi": {"type": "boolean", "description": "true = en magasin autour de moi."},
        },
        "required": ["produit"],
    },
    lent=True,
    phrase_attente="Je compare les offres.",
    final=True,
    affichage="toujours",
)
def chercher_produit(produit: str = "", budget: str = "", pres_de_moi: bool = False, **autres) -> str:
    args = {"produit": produit, "budget": budget, "pres_de_moi": pres_de_moi}
    if pres_de_moi:
        question = _demander_lieu("chercher_produit", args)
        if question:
            return question
    sujet = _sujet(produit)
    requetes = [f"{sujet} prix", f"{sujet} meilleur rapport qualite prix avis comparatif"]
    lieu = ""
    if pres_de_moi:
        ville, rayon = _lieu_pour(args)
        requetes.append(f"acheter {sujet} magasin {ville}")
        lieu = f"{ville} ({rayon})" if rayon else ville
    contexte = ((f"Budget : {budget}. " if budget else "Budget non precise : demande-le a la fin si utile. ")
                + (f"Joseph veut l'acheter en magasin pres de {lieu}. " if lieu else "")
                + "Compare 2 ou 3 options (rapport qualite-prix d'abord).")
    return _repondre("produit", produit, requetes, contexte, lieu)


@outil(
    nom="proposer_recette",
    description="CUISINE : propose des recettes selon les envies et les ingredients dispo, les "
                "explique, et suggere ou trouver les ingredients pres de la localisation courante "
                "(si elle est connue). Pour 'qu'est-ce que je cuisine ce soir avec des courgettes', "
                "'une recette de curry rapide', 'idee de dessert sans four'.",
    parametres={
        "type": "object",
        "properties": {
            "envie": {"type": "string", "description": "L'envie, le plat ou l'occasion."},
            "ingredients": {"type": "string", "description": "Ingredients disponibles, s'ils sont dits."},
            "contraintes": {"type": "string", "description": "Temps, regime, nombre de personnes..."},
        },
        "required": ["envie"],
    },
    lent=True,
    phrase_attente="Je regarde ce qu'on peut cuisiner.",
    final=True,
    affichage="toujours",
)
def proposer_recette(envie: str = "", ingredients: str = "", contraintes: str = "", **autres) -> str:
    sujet = _sujet(" ".join(x for x in (envie, ingredients) if x))
    requetes = [f"recette {sujet}"]
    loc = q.localisation()
    contexte = (f"Ingredients disponibles : {ingredients or 'non precises'}. Contraintes : "
                f"{contraintes or 'aucune dite'}. Propose 1 ou 2 recettes, explique les etapes "
                "cles simplement, et demande ce qui fait le plus envie.")
    lieu = ""
    if loc and not q.a_confirmer():
        cuisine = re.search(r"\b(asiatique|japonais|chinois|thai|indien|africain|libanais|mexicain|"
                            r"italien|coreen|vietnamien|marocain|antillais|portugais)\w*", q.normaliser(sujet))
        requetes.append(f"epicerie {cuisine.group(1) if cuisine else 'marche primeur'} {loc['ville']}")
        lieu = q.decrire(loc)
        contexte += (f"\nJoseph est a {lieu} : suggere ou trouver les ingredients d'apres les "
                     "resultats (marche, epicerie specialisee...), horaires a verifier.")
    else:
        contexte += ("\nLocalisation inconnue : ne suggere pas de magasin precis ; propose a la "
                     "fin de chercher ou acheter les ingredients s'il te dit ou il est.")
    return _repondre("recette", envie, requetes, contexte, lieu)


# ------------------------------------------------------------------ routage direct

_VIDES_SUJET = {"trouve", "trouver", "cherche", "chercher", "je", "moi", "me", "m", "un", "une", "des",
                "le", "la", "les", "l", "du", "de", "d", "bon", "bonne", "pres", "autour", "ici",
                "jarvis", "hey", "tu", "peux", "pourrais", "connais", "conseille", "conseiller",
                "recommande", "recommander", "propose", "proposer", "ou", "est", "ce", "qu", "que",
                "il", "y", "a", "dans", "coin", "quartier", "voudrais", "veux", "aimerais",
                "acheter", "achete", "trouver", "pas", "loin", "s", "plait", "stp", "quel", "quelle",
                "donne", "moi", "idee", "idees", "envie", "j", "ai", "faire", "fais"}


def _sujet(phrase):
    """Mots utiles pour la requete web (« trouve-moi un bon restaurant japonais pas loin » ->
    « restaurant japonais »)."""
    texte = q.normaliser(phrase)
    texte = re.sub(r"\b(pas loin|pres de moi|pres d ici|autour de moi|dans le coin|a cote|"
                   r"en magasin|ce soir|ce midi|aujourd hui)\b", " ", texte)
    texte = texte.replace("pas cher", "pas_cher").replace("moins cher", "moins_cher")
    mots = [m.replace("_", " ") for m in texte.split() if m not in _VIDES_SUJET]
    return " ".join(mots) or q.normaliser(phrase)


_LIEUX = ("restaurant", "resto", "boulangerie", "patisserie", "pharmacie", "supermarche", "marche",
          "cafe", "bar", "boutique", "magasin", "coiffeur", "barbier", "garage", "parc", "musee",
          "hotel", "epicerie", "boucherie", "fromagerie", "poissonnerie", "salle de sport", "laverie",
          "medecin", "dentiste", "hopital", "station essence", "banque", "poste", "cinema",
          "brasserie", "pizzeria", "kebab", "sushi", "librairie", "fleuriste", "pressing",
          "primeur", "caviste", "glacier", "salon de the", "piscine", "parking")
_CUISINE = re.compile(r"\b(recette|recettes|cuisiner|cuisine|quoi manger|que manger|je mange quoi|"
                      r"idee de (plat|repas|dessert|diner|dejeuner)|qu est ce que je (fais|prepare|"
                      r"cuisine|mange)|preparer (un|une|le|la|des)|faire (a|un|une) (manger|gateau|"
                      r"tarte|dessert|plat))\b")
_ACHAT = re.compile(r"\b(ou acheter|ou trouver|acheter|achete|commander|je cherche (un|une|des)|"
                    r"compare|comparer|comparatif|meilleur prix|pas cher|moins cher|bon plan|"
                    r"combien coute|combien coutent|prix d|prix du|prix de|rapport qualite prix)\b")
_PROXIMITE = re.compile(r"\b(pres de moi|pres d ici|autour de moi|dans le coin|pas loin|a cote|"
                        r"en magasin|dans le quartier|proche)\b")
_QUESTION_LOC = re.compile(r"^(ou suis je|ou je suis|quelle (est )?ma (ville|localisation|position)|"
                           r"tu sais ou je suis|ma localisation)")


def router_quotidien(phrase, piece=""):
    if piece:
        return None
    brut = str(phrase or "").strip()
    brut = re.sub(r"^\s*(hey\s+)?jarvis[\s,:]*", "", brut, flags=re.I)
    texte = q.normaliser(brut)
    if not texte:
        return None
    # 1. Reponse a « dans quelle ville, quel rayon ? » : relance la recherche en attente.
    if _ATTENTE["outil"] and time.time() - _ATTENTE["t"] < DELAI_ATTENTE:
        ville, rayon = q.extraire_ville(brut), q.extraire_rayon(brut)
        if ville or rayon:
            return "definir_localisation", {"ville": ville, "rayon": rayon}
        if texte in ("oui", "oui toujours", "toujours", "c est ca", "exact", "oui j y suis"):
            return "definir_localisation", {"confirme": True}
    # 2. « je suis a Lyon maintenant », « cherche dans un rayon de 5 km ».
    if re.match(r"(je suis|on est|nous sommes|je me trouve|je suis arrive|je suis de retour|"
                r"je loge|ma ville est|change de ville|ma localisation est)\b", texte):
        ville = q.extraire_ville(brut)
        if ville and not re.search(r"\b(en train|a la recherche|a court|en retard|a fond)\b", texte):
            return "definir_localisation", {"ville": ville, "rayon": q.extraire_rayon(brut)}
    if re.match(r"(cherche|recherche|regarde) (dans|sur) un rayon|(change|mets|regle) (le|mon) rayon", texte):
        rayon = q.extraire_rayon(brut)
        if rayon:
            return "definir_localisation", {"rayon": rayon}
    if _QUESTION_LOC.match(texte):
        return "ma_localisation", {}
    # 3. Cuisine.
    if _CUISINE.search(texte):
        return "proposer_recette", {"envie": brut}
    # 4. Lieux autour de moi (avant les achats : « ou trouver une pharmacie »).
    ville = ""
    m = re.search(r"\b(?:a|à|sur)\s+([A-ZÀ-Ý][\w\-']+(?:[ -][A-ZÀ-Ý][\w\-']+)*)", brut)
    if m:
        ville = m.group(1)
    if any(re.search(rf"\b{lieu}s?\b", texte) for lieu in _LIEUX) and re.search(
            r"\b(trouve|cherche|conseille|recommande|connais|ou|un bon|une bonne|meilleur|"
            r"meilleure|pres|autour|coin|proche|sympa|ouvert)\b", texte):
        args = {"besoin": brut}
        if ville:
            args["ville"] = ville
        return "chercher_lieu", args
    # 5. Courses et shopping.
    if _ACHAT.search(texte) and not re.search(r"\b(fichier|document|pdf|datasheet|mon cv|image)\b", texte):
        return "chercher_produit", {"produit": brut, "pres_de_moi": bool(_PROXIMITE.search(texte))}
    return None
