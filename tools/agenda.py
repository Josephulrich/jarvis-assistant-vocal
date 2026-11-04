"""Google Agenda : lecture de TOUS tes agendas + creation/suppression d'evenements.

API officielle google-api-python-client, OAuth2. Voir docs/agenda.md pour creer
les identifiants sur console.cloud.google.com.

- get_events(periode) : lit tous les agendas inclus (config agenda.calendriers ;
  vide = tous), y compris les agendas abonnes iCal (ex. deadlines Loopstr).
- create_event : cree dans l'agenda principal seulement, avec confirmation vocale.
- delete_event : supprime avec confirmation ; refuse proprement sur un agenda
  abonne (lecture seule).

Identifiants stockes localement (google_credentials.json + google_token.json),
tous deux gitignores. Aucun secret versionne.

Premier lancement (lister tes agendas pour choisir dans config.yaml) :
    uv run python -m tools.agenda
"""
import datetime as dt
import logging
import re
from pathlib import Path

from core.config import reglage
from core.registre import outil
from core.util import sans_accents

LOG = logging.getLogger("jarvis")

SCOPES = ["https://www.googleapis.com/auth/calendar"]
_RACINE = Path(__file__).resolve().parent.parent
_SERVICE = None

_JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]


def router_agenda(phrase, piece=""):
    """Route les formulations naturelles qui demandent de consulter l'agenda."""
    normalisee = " ".join(
        re.sub(r"[^a-z0-9]+", " ", sans_accents(str(phrase or "").lower())).split()
    )
    mots = set(normalisee.split())
    parle_agenda = bool(mots & {
        "agenda", "calendrier", "evenement", "evenements",
        "rendez", "reunion", "reunions", "planning",
    })
    if not parle_agenda:
        return None

    # La création et la suppression doivent passer par l'outil dédié et sa
    # confirmation, jamais par la route de simple consultation.
    if mots & {
        "ajoute", "ajouter", "cree", "creer", "programme", "programmer",
        "planifie", "planifier", "organise", "organiser", "bloque", "bloquer",
        "supprime", "supprimer", "annule", "annuler",
    }:
        return None

    demande_consultation = bool(mots & {
        "parle", "parler", "raconte", "raconter", "dis", "dire", "donne", "donner",
        "fais", "faire", "resume", "resumer", "recap", "bilan", "consulte",
        "consulter", "regarde", "regarder", "lis", "lire", "montre", "montrer",
        "affiche", "afficher", "verifie", "verifier", "quoi", "quels", "quelles",
        "prevu", "prevoit", "ai", "j", "as", "savoir", "programme", "quelque",
        "chose", "voir", "jeter", "jette", "oeil", "coup",
    })
    if not demande_consultation:
        return None
    return "get_events", {"periode": str(phrase or "aujourd'hui")}


# ------------------------------------------------------------------ connexion

def _chemin(cle, defaut):
    p = reglage(cle, defaut) or defaut
    p = Path(p)
    return p if p.is_absolute() else (_RACINE / p)


from core.api_erreurs import ACCES_GOOGLE_EXPIRE


def _service(sans_interaction=False, reautoriser=False):
    global _SERVICE
    if _SERVICE is not None and not reautoriser:
        return _SERVICE
    try:
        import truststore
        truststore.inject_into_ssl()
    except Exception:
        pass
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build

    fichier_ident = _chemin("agenda.credentials", "google_credentials.json")
    fichier_token = _chemin("agenda.token", "google_token.json")

    creds = None
    if fichier_token.exists() and not reautoriser:
        creds = Credentials.from_authorized_user_file(str(fichier_token), SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except RefreshError:       # jamais de navigateur au milieu d'une reponse vocale
                raise RuntimeError(ACCES_GOOGLE_EXPIRE) from None
        else:
            if sans_interaction:
                raise RuntimeError(
                    "L'agenda doit être autorisé avant d'activer sa préparation automatique.")
            if not fichier_ident.exists():
                raise FileNotFoundError(
                    f"identifiants Google absents ({fichier_ident.name}). Voir docs/agenda.md.")
            flow = InstalledAppFlow.from_client_secrets_file(str(fichier_ident), SCOPES)
            creds = flow.run_local_server(port=0)
        fichier_token.write_text(creds.to_json(), encoding="utf-8")
    _SERVICE = build("calendar", "v3", credentials=creds, cache_discovery=False)
    return _SERVICE


def _calendriers(service):
    """Agendas a inclure : {id: {nom, role}}. config agenda.calendriers = ids OU noms
    (vide -> tous)."""
    items = service.calendarList().list().execute().get("items", [])
    tous = {c["id"]: {"nom": c.get("summary", ""), "role": c.get("accessRole", "")}
            for c in items}
    conf = reglage("agenda.calendriers", None)
    if not conf:
        return tous
    choisis = {cid: info for cid, info in tous.items()
               if cid in conf or info["nom"] in conf}
    return choisis or tous


# -------------------------------------------------------------------- periode

def _local(d):
    return d.astimezone()


def _periode(texte):
    """Renvoie (debut, fin, libelle) en datetimes locaux tz-aware."""
    t = sans_accents((texte or "").lower())
    maintenant = dt.datetime.now().astimezone()
    minuit = maintenant.replace(hour=0, minute=0, second=0, microsecond=0)
    jour = dt.timedelta(days=1)

    def bornes(debut, nb_jours, libelle):
        return debut, debut + dt.timedelta(days=nb_jours), libelle

    if "apres-demain" in t:
        return bornes(minuit + 2 * jour, 1, "apres-demain")
    if "demain" in t:
        return bornes(minuit + jour, 1, "demain")
    if "week-end" in t or "weekend" in t:
        # prochain samedi 00h -> lundi 00h
        delta = (5 - minuit.weekday()) % 7
        sam = minuit + dt.timedelta(days=delta)
        return sam, sam + 2 * jour, "ce week-end"
    if "prochaine" in t and "semaine" in t:
        lundi = minuit + dt.timedelta(days=(7 - minuit.weekday()))
        return lundi, lundi + 7 * jour, "la semaine prochaine"
    if "semaine" in t:
        lundi = minuit - dt.timedelta(days=minuit.weekday())
        return lundi, lundi + 7 * jour, "cette semaine"
    if "mois" in t:
        debut = minuit.replace(day=1)
        mois_suivant = (debut.replace(day=28) + 4 * jour).replace(day=1)
        return debut, mois_suivant, "ce mois-ci"
    return bornes(minuit, 1, "aujourd'hui")


# -------------------------------------------------------------- mise en forme

def _debut_ev(e):
    s = e.get("start", {})
    if "dateTime" in s:
        return dt.datetime.fromisoformat(s["dateTime"]), False
    if "date" in s:
        return dt.datetime.fromisoformat(s["date"]).replace(tzinfo=dt.timezone.utc).astimezone(), True
    return None, False


def _heure_fr(d):
    return f"{d.hour}h" if d.minute == 0 else f"{d.hour}h{d.minute:02d}"


def _jour_fr(d):
    auj = dt.datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    j = d.replace(hour=0, minute=0, second=0, microsecond=0)
    if j == auj:
        return "aujourd'hui"
    if j == auj + dt.timedelta(days=1):
        return "demain"
    return f"{_JOURS[d.weekday()]} {d.day}"


def _est_loopstr(nom):
    return "loopstr" in sans_accents(nom)


def _formuler(evenements, libelle):
    """Groupe par jour, phrase naturelle en francais."""
    par_jour = {}
    for d, tout_jour, titre, cal in evenements:
        cle = d.replace(hour=0, minute=0, second=0, microsecond=0)
        par_jour.setdefault(cle, []).append((d, tout_jour, titre, cal))

    phrases = []
    multi = len(par_jour) > 1
    for cle in sorted(par_jour):
        items = []
        for d, tout_jour, titre, cal in par_jour[cle]:
            quand = "toute la journee" if tout_jour else f"a {_heure_fr(d)}"
            marque = " (deadline)" if _est_loopstr(cal) else ""
            items.append(f"{quand} {titre}{marque}")
        prefixe = f"{_jour_fr(cle)} : " if multi else ""
        phrases.append(prefixe + " ; ".join(items) + ".")
    tete = "" if multi else f"{libelle.capitalize()}, tu as : "
    return (tete + " ".join(phrases)).strip()


# ---------------------------------------------------------------------- outils

def _msg_config(e):
    if isinstance(e, FileNotFoundError):
        return (
            "Google Agenda n'est pas encore connecté : il manque "
            "google_credentials.json à la racine du projet. La configuration IMAP "
            "des mails ne donne pas accès à l'agenda. Suis les étapes OAuth de "
            "docs/agenda.md, puis lance `uv run python -m tools.agenda` et autorise "
            "ton compte Google dans la fenêtre du navigateur."
        )
    return (f"Je n'accede pas a ton agenda Google ({e}). Verifie les identifiants "
            "(docs/agenda.md) puis relance.")


@outil(
    nom="get_events",
    description="Lit l'agenda Google (TOUS les agendas inclus, y compris abonnes iCal) "
                "et repond naturellement. Pour 'j'ai quoi demain', 'mon planning de la "
                "semaine', 'qu'est-ce que j'ai aujourd'hui', 'ce week-end'.",
    parametres={
        "type": "object",
        "properties": {
            "periode": {"type": "string",
                        "description": "aujourd'hui, demain, cette semaine, la semaine "
                                       "prochaine, ce week-end, ce mois..."}
        },
    },
    lent=True,
    phrase_attente="Je regarde ton agenda.",
)
def get_events(periode: str = "aujourd'hui") -> str:
    try:
        service = _service()
    except Exception as e:
        LOG.exception("get_events: service")
        return _msg_config(e)
    debut, fin, libelle = _periode(periode)
    evenements = []
    for cid, info in _calendriers(service).items():
        try:
            res = service.events().list(
                calendarId=cid, timeMin=debut.isoformat(), timeMax=fin.isoformat(),
                singleEvents=True, orderBy="startTime", maxResults=50).execute()
        except Exception:
            continue
        for e in res.get("items", []):
            d, tout_jour = _debut_ev(e)
            if d is None:
                continue
            titre = e.get("summary", "(sans titre)")
            evenements.append((d, tout_jour, titre, info["nom"]))
    if not evenements:
        return f"Rien de prevu {libelle}."
    evenements.sort(key=lambda x: x[0])
    return _formuler(evenements, libelle)


def evenements_entre(debut: dt.datetime, fin: dt.datetime) -> list[dict]:
    """Événements non interactifs d'une plage, pour les automatismes opt-in."""
    service = _service(sans_interaction=True)
    resultat = []
    for cid, info in _calendriers(service).items():
        res = service.events().list(
            calendarId=cid, timeMin=debut.isoformat(), timeMax=fin.isoformat(),
            singleEvents=True, orderBy="startTime", maxResults=50,
        ).execute()
        for evenement in res.get("items", []):
            commence, toute_journee = _debut_ev(evenement)
            if commence is None or toute_journee:
                continue
            resultat.append({
                "id": str(evenement.get("id") or ""),
                "titre": str(evenement.get("summary") or "(sans titre)"),
                "debut": commence,
                "lieu": str(evenement.get("location") or ""),
                "description": str(evenement.get("description") or "")[:4000],
                "organisateur": str(
                    (evenement.get("organizer") or {}).get("email") or "").strip(),
                "participants": [
                    str(personne.get("email") or "").strip()
                    for personne in evenement.get("attendees", [])
                    if personne.get("email")
                ],
                "calendrier": info["nom"],
            })
    return sorted(resultat, key=lambda evenement: evenement["debut"])


# ---- creation

def _combiner(date_txt, heure_txt):
    """(date, heure) souples -> datetime local. date en ISO de preference."""
    maintenant = dt.datetime.now().astimezone()
    d = None
    if not isinstance(date_txt, str) or not date_txt.strip():
        raise ValueError("Indique une date précise pour l'événement.")
    date_txt = date_txt.strip()
    try:
        d = dt.date.fromisoformat(date_txt[:10])
    except ValueError:
        t = sans_accents(date_txt.lower())
        base = maintenant.date()
        if "apres-demain" in t:
            d = base + dt.timedelta(days=2)
        elif "demain" in t:
            d = base + dt.timedelta(days=1)
        elif "aujourd" in t:
            d = base
        else:
            for i, nom in enumerate(_JOURS):
                if nom in t:
                    delta = (i - maintenant.weekday()) % 7 or 7
                    d = base + dt.timedelta(days=delta)
                    break
    if d is None:
        raise ValueError(
            "Date non reconnue. Indique une date comme « demain » ou « 2026-10-28 »."
        )
    if not isinstance(heure_txt, str) or not heure_txt.strip():
        raise ValueError("Indique l'heure de l'événement, par exemple « 15h30 ».")
    ht = sans_accents(heure_txt.lower().replace("h", ":")).strip()
    if ht.endswith(":"):
        ht = ht[:-1]
    parts = ht.split(":")
    if len(parts) > 2:
        raise ValueError("Heure non reconnue. Utilise le format « 15h30 » ou « 15:30 ».")
    try:
        h = int(parts[0])
        m = int(parts[1]) if len(parts) == 2 else 0
    except ValueError as erreur:
        raise ValueError(
            "Heure non reconnue. Utilise le format « 15h30 » ou « 15:30 »."
        ) from erreur
    if not 0 <= h <= 23 or not 0 <= m <= 59:
        raise ValueError("L'heure doit être comprise entre 00:00 et 23:59.")
    return dt.datetime(d.year, d.month, d.day, h, m).astimezone()


def _valider_duree(duree_minutes):
    if (not isinstance(duree_minutes, int) or isinstance(duree_minutes, bool)
            or not 1 <= duree_minutes <= 1440):
        raise ValueError("La durée doit être comprise entre 1 et 1440 minutes.")
    return duree_minutes


def _annonce_creation(args):
    titre = args.get("titre", "")
    if not isinstance(titre, str) or not titre.strip():
        raise ValueError("Indique un titre pour l'événement.")
    debut = _combiner(args.get("date", ""), args.get("heure", ""))
    duree = _valider_duree(args.get("duree_minutes", 60))
    return (f"Je vais ajouter : {titre.strip()} le {_jour_fr(debut)} a "
            f"{_heure_fr(debut)} pour {duree} minutes.")


@outil(
    nom="create_event",
    description="Crée un événement dans l'agenda Google principal. Utilise cet outil "
                "quand l'utilisateur veut programmer, planifier, organiser ou bloquer "
                "un rendez-vous, une réunion ou un événement, même s'il ne dit pas "
                "« ajoute à mon agenda ». Comprends les formulations naturelles et "
                "extrais le titre, la date, l'heure et la durée. Convertis une date "
                "relative avec la date actuelle. Si le titre, la date ou l'heure manque "
                "ou est ambigu, demande une précision au lieu d'inventer une valeur. "
                "Date AAAA-MM-JJ, heure HH:MM.",
    parametres={
        "type": "object",
        "properties": {
            "titre": {"type": "string"},
            "date": {"type": "string", "description": "AAAA-MM-JJ (ou 'demain', 'jeudi')."},
            "heure": {"type": "string", "description": "HH:MM (ou '15h', '15h30')."},
            "duree_minutes": {"type": "integer", "description": "Duree en minutes (defaut 60)."},
        },
        "required": ["titre", "date", "heure"],
    },
    confirmation=True,
    annonce=_annonce_creation,
)
def create_event(titre: str, date: str, heure: str, duree_minutes: int = 60) -> str:
    titre = titre.strip() if isinstance(titre, str) else ""
    if not titre:
        return "Indique un titre pour l'événement."
    try:
        debut = _combiner(date, heure)
        duree_minutes = _valider_duree(duree_minutes)
    except ValueError as erreur:
        return str(erreur)
    try:
        service = _service()
    except Exception as e:
        return _msg_config(e)
    fin = debut + dt.timedelta(minutes=duree_minutes)
    cal = reglage("agenda.calendrier_principal", "primary")
    try:
        service.events().insert(calendarId=cal, body={
            "summary": titre,
            "start": {"dateTime": debut.isoformat()},
            "end": {"dateTime": fin.isoformat()},
        }).execute()
    except Exception as e:
        LOG.exception("create_event")
        return f"Je n'ai pas pu creer l'evenement ({e})."
    return f"C'est ajoute : {titre}, {_jour_fr(debut)} a {_heure_fr(debut)}."


# ---- suppression

def _trouver(service, recherche, periode):
    """Renvoie la liste des (cid, event, role, nom) correspondants dans la periode."""
    debut, fin, _ = _periode(periode)
    cible = sans_accents((recherche or "").lower())
    trouves = []
    for cid, info in _calendriers(service).items():
        try:
            res = service.events().list(
                calendarId=cid, timeMin=debut.isoformat(), timeMax=fin.isoformat(),
                singleEvents=True, orderBy="startTime", maxResults=50).execute()
        except Exception:
            continue
        for e in res.get("items", []):
            if cible in sans_accents(e.get("summary", "")):
                trouves.append((cid, e, info["role"], info["nom"]))
    return trouves


def _annonce_suppression(args):
    try:
        service = _service()
        trouves = _trouver(service, args.get("recherche", ""), args.get("periode", "cette semaine"))
    except Exception:
        trouves = []
    if not trouves:
        return "Je ne trouve aucun evenement correspondant a supprimer."
    if len(trouves) > 1:
        titres = ", ".join(e.get("summary", "") for _, e, _, _ in trouves[:4])
        return f"Plusieurs evenements correspondent ({titres}). Precise lequel."
    _, e, role, _ = trouves[0]
    d, _tj = _debut_ev(e)
    quand = f" le {_jour_fr(d)} a {_heure_fr(d)}" if d else ""
    return f"Je vais supprimer : {e.get('summary','')}{quand}."


@outil(
    nom="delete_event",
    description="Supprime un evenement de l'agenda. Pour 'annule mon rdv coiffeur', "
                "'supprime la reunion de jeudi'. Cherche par mot-cle sur la periode.",
    parametres={
        "type": "object",
        "properties": {
            "recherche": {"type": "string", "description": "Mot-cle du titre a supprimer."},
            "periode": {"type": "string", "description": "Ou chercher (defaut : cette semaine)."},
        },
        "required": ["recherche"],
    },
    confirmation=True,
    annonce=_annonce_suppression,
)
def delete_event(recherche: str, periode: str = "cette semaine") -> str:
    try:
        service = _service()
    except Exception as e:
        return _msg_config(e)
    trouves = _trouver(service, recherche, periode)
    if not trouves:
        return "Je n'ai trouve aucun evenement correspondant."
    if len(trouves) > 1:
        return ("Plusieurs evenements correspondent, je prefere ne rien supprimer. "
                "Precise le titre ou la date.")
    cid, e, role, nom = trouves[0]
    if role not in ("owner", "writer"):
        return (f"'{e.get('summary','')}' est dans l'agenda abonne \"{nom}\" (lecture "
                "seule) : je ne peux pas l'y supprimer, c'est a gerer a la source.")
    try:
        service.events().delete(calendarId=cid, eventId=e["id"]).execute()
    except Exception as ex:
        LOG.exception("delete_event")
        return f"Je n'ai pas pu supprimer ({ex})."
    return f"C'est supprime : {e.get('summary','')}."


# -------------------------------------- premier lancement : lister les agendas

if __name__ == "__main__":
    try:
        svc = _service()
        items = svc.calendarList().list().execute().get("items", [])
    except Exception as ex:
        print("Erreur :", ex)
        raise SystemExit(1)
    print(f"\n{len(items)} agenda(s) trouve(s) :\n")
    for c in items:
        print(f"  - {c.get('summary','')}   [{c.get('accessRole','')}]")
        print(f"      id: {c['id']}")
    print("\nDans config.yaml, sous agenda.calendriers, mets les noms (ou ids) a "
          "inclure, ex :\n")
    print("agenda:")
    print("  calendriers:")
    for c in items:
        print(f"    - \"{c.get('summary','')}\"")
    print("\n(Laisse la liste vide pour tout inclure.)")
