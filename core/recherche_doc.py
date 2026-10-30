"""Trouver la reponse dans une documentation (datasheet, manuel, notice, rapport).

    passages(texte, question, mots)  -> [Passage(page, section, texte, score)], meilleurs d'abord
    mots_cles(question)              -> mots de recherche francais + anglais

Une datasheet est en anglais, la question souvent en francais : les mots-cles sont
traduits (modele de langage local, sinon lexique technique). Les passages sont classes
par BM25 (un terme rare comme « USART2 » ou « LQFP100 » pese plus qu'un mot courant) ;
le sommaire (lignes « . . . . 37 ») est ecarte. Chaque passage garde sa page et la
section en cours (« 5.3.1 General operating conditions ») pour dire OU est l'info.
"""
import logging
import math
import re
from dataclasses import dataclass

from core.util import sans_accents

LOG = logging.getLogger("jarvis.doc")

TAILLE = 1300                       # caracteres par passage
_TITRE = re.compile(r"^\s*((?:\d+\.){0,4}\d+)\s+([A-Z][^\n]{3,90})$")
_POINTILLES = re.compile(r"(?:\.\s?){6,}|…{2,}")

_VIDES = {
    # francais
    "le", "la", "les", "l", "un", "une", "des", "du", "de", "d", "et", "ou", "a", "au", "aux", "en",
    "dans", "sur", "pour", "par", "avec", "sans", "que", "qui", "quoi", "quel", "quelle", "quels",
    "quelles", "est", "sont", "ce", "cet", "cette", "ces", "il", "elle", "on", "je", "j", "tu",
    "mon", "ma", "mes", "ton", "ta", "son", "sa", "se", "ne", "pas", "plus", "moins", "comment",
    "combien", "pourquoi", "quand", "y", "a", "t", "faut", "dois", "doit", "peux", "peut",
    "marche", "fonctionne", "probleme", "souci", "ai", "as", "avoir", "etre", "fait", "faire",
    "dit", "dis", "moi", "document", "datasheet", "pdf", "fichier", "doc", "documentation",
    "jarvis", "hey", "donne", "trouve", "cherche", "regarde", "selon", "apres", "dedans", "c",
    "qu", "s", "n", "si", "bien", "tres", "quelle", "valeur", "info", "information",
    "ouvre", "ouvrir", "lis", "lire", "explique", "montre", "affiche", "aide", "aider", "veux",
    "voudrais", "besoin", "sais", "savoir", "communique",
    # anglais
    "the", "of", "and", "to", "in", "is", "for", "on", "with", "by", "be", "this", "that", "are",
    "it", "as", "at", "or", "from", "an", "can", "which", "what", "how", "not", "no", "see",
}
# Secours sans modele de langage : vocabulaire des datasheets.
LEXIQUE = {
    "tension": ["voltage", "vdd", "supply"], "alimentation": ["supply", "power", "vdd", "vcc"],
    "maximale": ["maximum", "max", "absolute"], "maximum": ["maximum", "max"],
    "minimale": ["minimum", "min"], "broche": ["pin", "pinout"], "broches": ["pins", "pinout"],
    "brochage": ["pinout", "pin"], "frequence": ["frequency", "clock", "mhz"],
    "horloge": ["clock", "oscillator", "rcc"], "courant": ["current", "ma"],
    "consommation": ["consumption", "current", "power"], "temperature": ["temperature", "ambient"],
    "boitier": ["package", "lqfp", "bga"], "memoire": ["memory", "flash", "sram"],
    "entree": ["input"], "sortie": ["output"], "resistance": ["resistance", "resistor", "pull"],
    "puissance": ["power", "dissipation"], "vitesse": ["speed", "baud", "rate"],
    "couple": ["torque"], "liaison": ["interface", "serial"], "serie": ["serial", "uart", "usart"],
    "uart": ["uart", "usart", "serial"], "communication": ["interface", "communication"],
    "reinitialisation": ["reset", "nrst"], "reset": ["reset", "nrst"], "veille": ["sleep", "standby", "stop"],
    "chauffe": ["thermal", "temperature", "power"], "chaud": ["thermal", "temperature"],
    "precision": ["accuracy", "resolution"], "convertisseur": ["adc", "dac", "converter"],
    "analogique": ["analog", "adc"], "numerique": ["digital"], "masse": ["ground", "vss", "gnd"],
    "condensateur": ["capacitor", "decoupling"], "quartz": ["crystal", "hse", "oscillator"],
    "programmation": ["programming", "swd", "jtag", "boot"], "demarrage": ["boot", "startup"],
    "minuterie": ["timer"], "timer": ["timer", "tim"], "pwm": ["pwm", "timer"],
    "dimensions": ["dimensions", "mechanical", "package"], "poids": ["weight", "mass"],
}


@dataclass
class Passage:
    page: int
    section: str
    texte: str
    score: float = 0.0

    @property
    def ou(self):
        """« page 45, section 5.3.1 General operating conditions »."""
        lieu = f"page {self.page}" if self.page else "debut du document"
        return lieu + (f", section {self.section}" if self.section else "")


def _norm(texte):
    return re.sub(r"[^a-z0-9]+", " ", sans_accents(str(texte).lower())).split()


# ------------------------------------------------------------------ decoupage

def decouper(texte):
    """Passages de ~TAILLE caracteres, chacun avec sa page et sa section."""
    morceaux = re.split(r"\[page (\d+)\]\n?", texte)
    pages = [(0, morceaux[0])] + [(int(morceaux[i]), morceaux[i + 1])
                                  for i in range(1, len(morceaux) - 1, 2)]
    section, sortie = "", []
    for numero, contenu in pages:
        courant, debut_section = [], section
        for ligne in contenu.splitlines():
            m = _TITRE.match(ligne)
            if m and _est_titre(m.group(1), m.group(2), ligne):
                section = f"{m.group(1)} {m.group(2).strip()}"
                if not any(l.strip() for l in courant):        # le passage commence par ce titre
                    debut_section = section
            courant.append(ligne)
            if sum(len(l) + 1 for l in courant) >= TAILLE:
                sortie.append(Passage(numero, _sections(debut_section, section), "\n".join(courant)))
                courant, debut_section = [], section
        if any(l.strip() for l in courant):
            sortie.append(Passage(numero, _sections(debut_section, section), "\n".join(courant)))
    return sortie


def _sections(debut, fin):
    """Section d'un passage ; s'il commence dans une section et finit dans une autre : les deux."""
    if debut and fin and debut != fin:
        return f"{debut}, puis {fin}"
    return fin or debut


def _est_titre(numero, titre, ligne):
    """« 5.3.1 General operating conditions » oui ; « 64 A1 10 », « 1.7 V <= VDD » non."""
    if _POINTILLES.search(ligne) or len(ligne) > 110 or int(numero.split(".")[0]) > 30:
        return False
    if re.search(r"[≤≥=±<>]", titre):
        return False
    mots = re.findall(r"[A-Za-z]{3,}", titre)
    chiffres = sum(c.isdigit() for c in titre)
    return len(mots) >= 2 and chiffres <= len(titre) * 0.2


# ------------------------------------------------------------------ mots-cles

def mots_simples(question):
    """Mots utiles de la question (sans mots vides), references techniques gardees."""
    # Les sigles courts comptent (TX, RX, PA2, I2C) : seuls les mots vides sont retires.
    return [m for m in _norm(question) if m not in _VIDES and len(m) >= 2]


def _traduits_lexique(mots):
    sortie = []
    for m in mots:
        sortie += LEXIQUE.get(m, LEXIQUE.get(m.rstrip("s"), []))
    return sortie


_SYSTEME_MOTS = (
    "Tu aides a chercher dans une documentation technique (datasheet, manuel), souvent en "
    "anglais. A partir de la question, donne 6 a 14 mots-cles de recherche : les termes "
    "techniques EN ANGLAIS tels qu'ils apparaissent dans une datasheet (ex. supply voltage, "
    "VDD, absolute maximum ratings, pinout, USART2, alternate function) et les mots francais "
    "importants. Garde tels quels les noms de composants et de broches. Reponds UNIQUEMENT par "
    "les mots-cles separes par des virgules.")


def mots_cles(question, modele=None):
    """Mots de recherche : ceux de la question + traduction anglaise (modele, sinon lexique)."""
    mots = mots_simples(question)
    ajouts = []
    if modele is not None:
        try:
            texte = modele(_SYSTEME_MOTS, question)
            dits = set(mots)
            for terme in re.split(r"[,;\n]", texte or "")[:20]:
                # Pas de reference chiffree inventee (« PA10 » alors qu'on demande USART2) :
                # seuls les termes generaux sont ajoutes ; les references viennent de la question.
                ajouts += [m for m in _norm(terme) if m not in _VIDES and len(m) > 1
                           and (m in dits or not re.search(r"\d", m))]
        except Exception:
            LOG.exception("doc: mots-cles par le modele")
    ajouts += _traduits_lexique(mots)
    vus, sortie = set(), []
    for m in mots + ajouts:
        if m not in vus:
            vus.add(m)
            sortie.append(m)
    return sortie


# ------------------------------------------------------------------ classement (BM25)

class Index:
    """Index BM25 des passages d'un document (construit une fois, reutilise)."""

    def __init__(self, texte):
        self.passages = decouper(texte)
        self.jetons = [_norm(p.texte) for p in self.passages]
        self.longueur_moyenne = (sum(len(j) for j in self.jetons) / len(self.jetons)) if self.jetons else 1
        self.frequences = {}
        for jetons in self.jetons:
            for mot in set(jetons):
                self.frequences[mot] = self.frequences.get(mot, 0) + 1
        self.sommaire = [len(_POINTILLES.findall(p.texte)) >= 3 for p in self.passages]

    def idf(self, mot):
        n = len(self.passages)
        f = self.frequences.get(mot, 0)
        return math.log(1 + (n - f + 0.5) / (f + 0.5))

    def noter(self, mots, question="", k1=1.4, b=0.75):
        """BM25 pondere : mots de la question x2, references techniques (lettres + chiffres,
        ex. usart2, lqfp100) x3, mots ajoutes par la traduction x1 ; bonus si deux mots
        consecutifs de la question se suivent aussi dans le passage (« usart2 tx »)."""
        dits = mots_simples(question) if question else []
        poids = {m: 1.0 for m in mots}
        for m in dits:
            poids[m] = 3.0 if re.search(r"[a-z]", m) and re.search(r"\d", m) else 2.0
        paires = [f"{a} {c}" for a, c in zip(dits, dits[1:])]
        notes = []
        for i, jetons in enumerate(self.jetons):
            compte = {}
            for j in jetons:
                compte[j] = compte.get(j, 0) + 1
            score = 0.0
            for m, w in poids.items():
                tf = compte.get(m, 0)
                if not tf:
                    continue
                score += w * self.idf(m) * tf * (k1 + 1) / (tf + k1 * (1 - b + b * len(jetons) / self.longueur_moyenne))
            if paires:
                suite = " ".join(jetons)
                for paire in paires:
                    if f" {paire} " in f" {suite} ":
                        a, c = paire.split()
                        score += 2 * (self.idf(a) + self.idf(c))
            if self.sommaire[i]:
                score *= 0.15                            # le sommaire n'est pas une reponse
            notes.append(score)
        return notes

    def meilleur_score(self, mots, question=""):
        notes = self.noter(mots, question)
        return max(notes) if notes else 0.0

    def passages_pour(self, mots, budget=9000, maximum=8, question=""):
        """Les meilleurs passages (dans le budget), meilleurs d'abord."""
        notes = self.noter(mots, question)
        ordre = sorted(range(len(notes)), key=lambda i: -notes[i])
        garde, total = [], 0
        for i in ordre[:maximum * 3]:
            if notes[i] <= 0 or len(garde) >= maximum:
                break
            if total + len(self.passages[i].texte) > budget:
                continue
            p = self.passages[i]
            garde.append(Passage(p.page, p.section, p.texte, notes[i]))
            total += len(p.texte)
        return garde


_INDEX = {}                                    # (cle du document) -> Index


def index_pour(cle, texte):
    """Index BM25 d'un document, garde en memoire (un gros PDF n'est indexe qu'une fois)."""
    if cle not in _INDEX:
        if len(_INDEX) > 8:
            _INDEX.clear()
        _INDEX[cle] = Index(texte)
    return _INDEX[cle]


def formater(passages):
    """Extraits pour le modele, chacun precede de son emplacement."""
    return "\n\n".join(f"[{p.ou}]\n{p.texte.strip()}" for p in passages)


def pertinent(index, question, seuil=2.5):
    """Vrai si la question parle vraisemblablement de ce document (un terme assez rare du
    document est present) : « quelle heure est-il » ne l'est pas."""
    mots = mots_simples(question) + _traduits_lexique(mots_simples(question))
    return index.meilleur_score(mots) >= seuil
