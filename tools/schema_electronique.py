"""Schemas electroniques a la voix : de VRAIS circuits avec symboles normalises (SchemDraw).

« fais-moi le schema d'une commande de MOSFET », « dessine un diviseur de tension »,
« schema d'un redressement avec transformateur » ; puis, a la voix : « ajoute une
resistance de pull-up », « remplace le bipolaire par un MOSFET », « mets un condensateur
de decouplage ».

Deroulement (meme logique ecris -> lance -> repare que la CAO, tools/cad.py) :
  1. le modele de langage ecrit un script SchemDraw (consigne SYSTEME_SCHEMA) ;
  2. le script tourne dans un processus a part (core/schema_executer.py : controle
     statique, noms autorises seulement, delai limite) qui ecrit le SVG ; un schema sans
     vrais composants, avec des composants qui se chevauchent ou un fil qui traverse un
     composant est refuse comme une erreur ;
  3. toute erreur est renvoyee au modele, qui corrige (schema.tentatives essais au plus) ;
  4. le SVG et son script sont enregistres dans output/schemas/, puis affiches dans la vue
     « Schema » du HUD (http://127.0.0.1:8770/schema) ou la visionneuse de Windows.

Symboles IEC par defaut (resistance rectangulaire) ; schema.norme: ieee pour le zigzag.
Niveau N1 : aucune action sur le monde, seulement un fichier dans output/schemas/.
"""
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

from core.config import reglage
from core.registre import outil
from core.util import sans_accents

LOG = logging.getLogger("jarvis.schema")

RACINE = Path(__file__).resolve().parent.parent
EXECUTEUR = RACINE / "core" / "schema_executer.py"

# ------------------------------------------------------------------ consigne modele

SYSTEME_SCHEMA = """Tu dessines des schemas electroniques avec la bibliotheque Python SchemDraw.

Regles strictes :
- Reponds UNIQUEMENT par un bloc ```python ... ```, sans explication autour.
- `schemdraw`, `elm` (schemdraw.elements) et `math` sont deja fournis : AUCUN import,
  aucun print, aucun d.save() (Jarvis enregistre lui-meme le schema).
- Tout se dessine dans `with schemdraw.Drawing() as d:` ; commence par
  `d.config(unit=3, fontsize=12)`. Un element cree dans le bloc est ajoute tout seul.
- ENCHAINEMENT : chaque element commence la ou le precedent finit. Une chaine
  +5 V -> R1 -> D1 -> masse se dessine SANS AUCUN fil (voir l'exemple de la LED). Un
  elm.Line ne sert qu'a relier deux points eloignes ; ne double jamais un composant par un fil.
- N'invente aucune methode : seulement .at() .to() .tox() .toy() .up() .down() .left()
  .right() .length() .label() .anchor() .reverse() .flip() .theta(), et d.config().
- Dessine les VRAIS composants avec leurs symboles normalises, relies par des fils
  (elm.Line). JAMAIS de blocs « partie commande / partie puissance », jamais de rectangle
  avec du texte a la place d'un composant.
- Repere chaque composant avec son nom et sa valeur : .label('R1\\n10 kΩ'), 'C1\\n100 nF',
  'Q1\\nIRLZ44N', 'D1\\n1N4007'. Choisis des valeurs realistes si elles manquent.
- Mise en page lisible : place les composants principaux a des coordonnees explicites
  .at((x, y)) espacees d'au moins 2 ; un fil ne traverse JAMAIS un composant (fais-le
  passer autour), deux composants ne se chevauchent jamais. Point de jonction : elm.Dot().

Composants (deux bornes : .up() .down() .left() .right(), .at(point), .to(point),
.tox(point) .toy(point), .length(n), .label(texte, loc='bottom'), ancres .start .end) :
elm.Resistor, elm.Capacitor (polar=True : chimique), elm.Inductor2 (bobine), elm.Diode,
elm.Zener, elm.LED, elm.Schottky, elm.Fuse, elm.Switch, elm.Potentiometer (ancre .tap),
elm.Lamp, elm.Motor, elm.Battery, elm.SourceV (continue), elm.SourceI, elm.SourceSin
(alternative), elm.Crystal.
Reperes : elm.Ground(), elm.Vdd().label('+5 V'), elm.Dot(), elm.Dot(open=True) (borne).
Transistors (placer avec .at() et .anchor('nom')) :
- elm.BjtNpn() / elm.BjtPnp() : ancres .base .collector .emitter (base a gauche) ;
- elm.NFet(bulk=False) / elm.PFet(bulk=False) : MOSFET, ancres .gate .drain .source ;
  la grille est a DROITE par defaut : ajoute .reverse() pour la mettre a gauche ;
- elm.IgbtN() : ancres .base (grille) .collector .emitter.
elm.Opamp(leads=True) : .in1 (entree -), .in2 (entree +), .out ; .flip() met l'entree +
en haut. elm.Transformer(t1=4, t2=4) : primaire .p1 .p2, secondaire .s1 .s2.
elm.Rectifier() (pont de diodes) : entrees alternatives .W .E, sortie + .N, sortie - .S.
Relais : dessine la bobine (elm.Inductor2) et le contact (elm.Switch) separement, avec le
meme repere K1. elm.Optocoupler(), elm.Ic555() pour un vrai NE555.

Exemple — LED et sa resistance de limitation sur 5 V (une chaine, aucun fil) :
```python
with schemdraw.Drawing() as d:
    d.config(unit=3, fontsize=12)
    elm.Vdd().label('+5 V')
    elm.Resistor().down().label('R1\\n150 Ω', loc='bottom')
    elm.LED().down().label('D1\\nLED rouge', loc='bottom')
    elm.Ground()
```

Exemple — diviseur de tension :
```python
with schemdraw.Drawing() as d:
    d.config(unit=3, fontsize=12)
    v = elm.SourceV().up().label('Vin\\n12 V')
    r1 = elm.Resistor().right().label('R1\\n10 kΩ')
    elm.Dot()
    r2 = elm.Resistor().down().label('R2\\n4,7 kΩ', loc='bottom')
    elm.Line().left().tox(v.start)
    elm.Ground().at(v.start)
    elm.Line().at(r1.end).right(2)
    elm.Dot(open=True).label('Vout', loc='right')
```

Exemple — commande d'un moteur par MOSFET canal N (cote bas) :
```python
with schemdraw.Drawing() as d:
    d.config(unit=3, fontsize=12)
    q = elm.NFet(bulk=False).reverse().at((6, 3)).label('Q1\\nIRLZ44N', loc='right')
    elm.Ground().at(q.source)
    elm.Dot(open=True).at((0, q.gate[1])).label('PWM\\n(MCU)', loc='left')
    r1 = elm.Resistor().right().label('R1\\n100 Ω')
    elm.Dot()
    elm.Line().to(q.gate)
    elm.Resistor().at(r1.end).down().label('R2\\n10 kΩ', loc='bottom')
    elm.Ground()
    elm.Line().at(q.drain).up(1)
    bas = elm.Dot()
    elm.Motor().up().label('M1', loc='bottom')
    haut = elm.Dot()
    elm.Vdd().label('+12 V')
    elm.Line().at(bas.center).right(2)
    elm.Diode().up().toy(haut.center).label('D1\\n1N4007', loc='bottom')
    elm.Line().tox(haut.center)
```

Exemple — amplificateur non inverseur, gain 10 :
```python
with schemdraw.Drawing() as d:
    d.config(unit=3, fontsize=12)
    op = elm.Opamp(leads=True).flip().at((4, 0)).label('U1\\nTL071', loc='center', ofst=0)
    elm.Dot(open=True).at((0, op.in2[1])).label('Vin', loc='left')
    elm.Line().to(op.in2)
    elm.Line().at(op.in1).left(1)
    elm.Line().down(1.5)
    noeud = elm.Dot()
    elm.Resistor().down().label('R1\\n1 kΩ', loc='bottom')
    elm.Ground()
    elm.Resistor().at(noeud.center).right().tox(op.out[0] + 1).label('R2\\n9 kΩ', loc='bottom')
    elm.Line().toy(op.out)
    sortie = elm.Dot()
    elm.Line().at(op.out).to(sortie.center)
    elm.Line().at(sortie.center).right(1.5)
    elm.Dot(open=True).label('Vout = 10 × Vin', loc='right')
```

Exemple — commande d'un relais par transistor NPN, diode de roue libre :
```python
with schemdraw.Drawing() as d:
    d.config(unit=3, fontsize=12)
    q = elm.BjtNpn(circle=True).at((6, 3)).label('Q1\\nBC547', loc='right')
    elm.Ground().at(q.emitter)
    elm.Dot(open=True).at((0, q.base[1])).label('Commande\\n(MCU)', loc='left')
    elm.Resistor().right().label('R1\\n1 kΩ')
    elm.Line().to(q.base)
    elm.Line().at(q.collector).up(1)
    bas = elm.Dot()
    elm.Inductor2().up().label('K1\\nbobine', loc='bottom')
    haut = elm.Dot()
    elm.Vdd().label('+12 V')
    elm.Line().at(bas.center).right(2)
    elm.Diode().up().toy(haut.center).label('D1\\n1N4148', loc='bottom')
    elm.Line().tox(haut.center)
    # Contact du relais, dessine a part (meme repere K1), en serie avec la charge
    elm.Dot(open=True).at((13, 8)).label('L', loc='left')
    elm.Switch().down().label('K1\\ncontact', loc='bottom')
    elm.Lamp().down().label('LA1\\nlampe 230 V', loc='bottom')
    elm.Dot(open=True).label('N', loc='left')
```

Exemple — redressement double alternance avec transformateur :
```python
with schemdraw.Drawing() as d:
    d.config(unit=3, fontsize=12)
    t = elm.Transformer(t1=4, t2=4).at((3, 0)).label('T1\\n230 V / 12 V', loc='top')
    src = elm.SourceSin().at((0, t.p2[1])).up().toy(t.p1).label('230 V\\n50 Hz', loc='left')
    elm.Line().at(src.end).to(t.p1)
    elm.Line().at(src.start).to(t.p2)
    pont = elm.Rectifier().at((6, t.s2[1] - 1.5)).label('B1', loc='top')
    elm.Line().at(t.s1).tox(pont.W)
    elm.Line().toy(pont.W)
    elm.Line().at(t.s2).toy(pont.S[1] - 0.8)
    elm.Line().tox(pont.E[0] + 0.8)
    elm.Line().toy(pont.E)
    elm.Line().tox(pont.E)
    xc = pont.E[0] + 2.5
    elm.Line().at(pont.N).tox(xc)
    plus = elm.Dot()
    elm.Line().right(2.5)
    elm.Resistor().down().toy(pont.S).label('Charge\\nRL', loc='bottom')
    elm.Line().tox(xc)
    moins = elm.Dot()
    elm.Line().tox(pont.S)
    elm.Capacitor(polar=True).at(plus.center).down().toy(moins.center).label('C1\\n2200 µF', loc='bottom')
    elm.Ground().at(moins.center)
```"""

# Conseils ajoutes a l'erreur renvoyee au modele, pour les erreurs SchemDraw classiques.
_CONSEILS = (
    (("has no attribute",),
     "Verifie le nom du composant ou de l'ancre dans la liste fournie (ex. NFet: .gate "
     ".drain .source ; BjtNpn: .base .collector .emitter)."),
    (("se chevauchent", "traverse"),
     "Place les composants a des coordonnees .at((x, y)) plus espacees et fais passer les "
     "fils autour (un fil horizontal puis vertical)."),
    (("pas un schema de circuit",),
     "Dessine chaque composant reel avec son symbole : elm.Resistor, elm.NFet, elm.Diode..."),
    (("import",), "Supprime tous les imports : schemdraw, elm et math sont fournis."),
)

# Noms parles des composants, pour annoncer le schema.
NOMS = {
    "ResistorIEC": "resistance", "ResistorIEEE": "resistance", "Resistor": "resistance",
    "Capacitor": "condensateur", "Capacitor2": "condensateur", "Inductor": "bobine",
    "Inductor2": "bobine", "Diode": "diode", "Zener": "diode Zener", "Schottky": "diode Schottky",
    "LED": "LED", "LED2": "LED", "NFet": "MOSFET canal N", "NMos": "MOSFET canal N",
    "PFet": "MOSFET canal P", "PMos": "MOSFET canal P", "BjtNpn": "transistor NPN",
    "BjtPnp": "transistor PNP", "Bjt": "transistor bipolaire", "IgbtN": "IGBT", "IgbtP": "IGBT",
    "Opamp": "ampli op", "Transformer": "transformateur", "Rectifier": "pont de diodes",
    "SourceV": "source de tension", "SourceI": "source de courant", "SourceSin": "source alternative",
    "Battery": "batterie", "BatteryCell": "pile", "Motor": "moteur", "Fuse": "fusible",
    "FuseIEC": "fusible", "FuseUS": "fusible", "Switch": "interrupteur", "Relay": "relais",
    "Optocoupler": "optocoupleur", "Crystal": "quartz", "Lamp": "lampe", "Speaker": "haut-parleur",
    "PotentiometerIEC": "potentiometre", "PotentiometerIEEE": "potentiometre", "Ic555": "NE555",
}

# ------------------------------------------------------------------ etat partage

_VERROU = threading.Lock()
_ETAT = {"version": 0, "statut": "vide", "description": "", "message": "", "fichier": "",
         "composants": {}, "tentative": 0, "tentatives": 0, "debut": 0.0, "t_pret": 0.0}
_SCRIPT = {"code": "", "description": "", "conception": None}
_VUE = {"t": 0.0}                       # derniere lecture de l'etat par la page /schema
DELAI_MODIFICATION = 1800               # « ajoute une resistance... » vise le schema affiche
_NOM_SUR = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,150}\.svg")


def _maj(**champs):
    with _VERROU:
        _ETAT.update(champs)
        _ETAT["version"] += 1


def dossier_sortie():
    brut = Path(str(reglage("schema.dossier", "output/schemas") or "output/schemas"))
    return brut if brut.is_absolute() else RACINE / brut


def galerie(maximum=30):
    """Noms des schemas enregistres, le plus recent d'abord."""
    try:
        fichiers = [f for f in dossier_sortie().iterdir() if f.is_file() and f.suffix == ".svg"]
    except OSError:
        return []
    fichiers.sort(key=lambda f: f.stat().st_mtime, reverse=True)
    return [f.name for f in fichiers[:maximum]]


def etat_public():
    """Etat lu par la page /schema (aucune donnee sensible)."""
    _VUE["t"] = time.time()
    with _VERROU:
        etat = json.loads(json.dumps(_ETAT))
    etat["galerie"] = galerie()
    if etat["statut"] == "generation":
        etat["ecoule"] = round(time.time() - etat["debut"], 1)
    return etat


def chemin_schema(nom):
    """SVG d'un schema d'apres son SEUL nom (jamais un chemin), ou None."""
    nom = str(nom or "")
    if not _NOM_SUR.fullmatch(nom):
        return None
    chemin = dossier_sortie() / nom
    return chemin if chemin.is_file() and chemin.parent == dossier_sortie() else None


# ------------------------------------------------------------------ reglages

def _tentatives():
    return max(1, min(int(reglage("schema.tentatives", 4) or 4), 6))


def _timeout():
    return max(5, min(int(reglage("schema.timeout", 30) or 30), 120))


def _norme():
    return "ieee" if str(reglage("schema.norme", "iec") or "iec").lower() == "ieee" else "iec"


# ------------------------------------------------------------------ ecris -> lance -> repare

def extraire_code(texte):
    """Code Python d'une reponse du modele (le plus long bloc ```python```, sinon tout)."""
    texte = str(texte or "")
    blocs = re.findall(r"```(?:python|py)?\s*\n(.*?)```", texte, re.S | re.I)
    from core.schema_executer import nettoyer
    return nettoyer(max(blocs, key=len) if blocs else texte)


def conseil(erreur):
    bas = (erreur or "").lower()
    return " ".join(texte for motifs, texte in _CONSEILS if any(m in bas for m in motifs))


def executer(code, travail):
    """Execute le script dans un processus a part. Renvoie (ok, infos | message d'erreur)."""
    from core.schema_executer import verifier
    try:
        verifier(code)                    # refus immediat, sans lancer de processus
    except ValueError as e:
        return False, str(e)
    travail = Path(travail)
    travail.mkdir(parents=True, exist_ok=True)
    script, sortie = travail / "schema.py", travail / "schema.svg"
    script.write_text(code, encoding="utf-8")
    environnement = {k: v for k, v in os.environ.items()
                     if k.upper() in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP")}
    try:
        r = subprocess.run([sys.executable, "-I", str(EXECUTEUR), str(script), str(sortie), _norme()],
                           cwd=travail, env=environnement, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=_timeout(),
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        return False, f"Le script a depasse {_timeout()} s (boucle infinie ?)."
    if r.returncode != 0 or not sortie.is_file():
        message = (r.stderr or r.stdout or "").strip()
        return False, message[:2500] or f"Echec de l'execution (code {r.returncode})."
    try:
        infos = json.loads((r.stdout or "").strip().splitlines()[-1])
    except (ValueError, IndexError):
        infos = {"composants": {}, "total": 0}
    return True, infos


def _demander_code(historique):
    """Mode local : schema.modele_ollama (sinon le modele de code de la CAO) ; sinon le
    modele cloud actif de Jarvis."""
    from core.routage import mode_actuel
    from tools import cad
    modele = str(reglage("schema.modele_ollama", "") or reglage("cad.modele_ollama", "") or "").strip()
    if modele and mode_actuel() == "local":
        return extraire_code(cad._demander_ollama(modele, SYSTEME_SCHEMA, historique))
    return extraire_code(cad._demander_texte(SYSTEME_SCHEMA, historique))


def boucle_generation(demande, notifier=None):
    """Ecris -> lance -> repare. Renvoie (ok, code, travail, infos | erreur)."""
    travail = dossier_sortie() / ".travail" / uuid.uuid4().hex[:12]
    historique = [{"role": "user", "content": demande}]
    code, erreur, precedente = "", "", ""
    meilleur = None                      # (nb de defauts, code, svg, infos) : jamais d'impasse
    total = _tentatives()
    for essai in range(1, total + 1):
        if notifier:
            notifier(essai, total)
        try:
            code = _demander_code(historique)
        except Exception as e:
            LOG.exception("schema: appel du modele")
            return False, code, travail, f"Le modele de langage ne repond pas ({e})."
        ok, resultat = executer(code, travail)
        defauts = (resultat.get("defauts") or []) if ok else []
        if ok and not defauts:
            LOG.info("schema: genere (essai %s/%s)", essai, total)
            return True, code, travail, resultat
        if ok:
            # dessine mais imparfait : on le garde s'il est le meilleur, et on tente mieux
            svg = (Path(travail) / "schema.svg").read_bytes()
            if meilleur is None or len(defauts) < meilleur[0]:
                meilleur = (len(defauts), code, svg, resultat)
            resultat = "Schema lisible mais a ameliorer : " + " ".join(defauts)
        erreur = resultat
        LOG.info("schema: essai %s/%s en echec : %s", essai, total, (erreur.splitlines() or [""])[0])
        derniere = (erreur.splitlines() or [""])[0]
        consigne = "Ce script a echoue. Erreur :\n" + erreur
        indice = conseil(erreur)
        if indice:
            consigne += "\nConseil : " + indice
        if derniere and derniere == precedente:
            consigne += "\nC'est la meme erreur qu'au dernier essai : change d'approche, plus simple."
        precedente = derniere
        historique += [
            {"role": "assistant", "content": f"```python\n{code}```"},
            {"role": "user", "content": consigne +
             "\nRenvoie le script complet corrige, uniquement le bloc ```python```."},
        ]
    if meilleur is not None:
        _n, code, svg, infos = meilleur
        (Path(travail) / "schema.svg").write_bytes(svg)
        infos = dict(infos, avertissement=" ".join(infos.get("defauts") or [])[:300])
        LOG.info("schema: meilleure version livree (%s defaut(s) de trace)", _n)
        return True, code, travail, infos
    return False, code, travail, erreur


# ------------------------------------------------------------------ affichage

def _url_vue():
    try:
        import hud
        return f"http://127.0.0.1:{hud.PORT}/schema"
    except Exception:
        return "http://127.0.0.1:8770/schema"


def ouvrir_vue():
    """Ouvre la vue « Schema » du HUD (fenetre Brave dediee), sauf si elle est deja ouverte
    (la page interroge l'etat chaque seconde). Renvoie False si impossible."""
    if time.time() - _VUE["t"] < 3:
        return True
    try:
        import webbrowser
        import hud
        if hud._SERVEUR is None:
            hud.demarrer(ouvrir=False)
        if hud.afficher_dans_hud("schema"):     # fenetre holographique du HUD Stark
            return True
        exe = hud._navigateur_application()
        if exe:
            subprocess.Popen([exe, f"--app={_url_vue()}", "--window-size=1200,900"], close_fds=True)
        else:
            webbrowser.open(_url_vue())
        return True
    except Exception:
        LOG.exception("schema: ouverture de la vue")
        return False


def _ouvrir_visionneuse(chemin):
    try:
        os.startfile(str(chemin))                  # application par defaut des .svg
        return True
    except Exception:
        LOG.exception("schema: ouverture de %s", chemin)
        return False


def _par_hud():
    return str(reglage("schema.affichage", "hud") or "hud").lower() != "visionneuse"


def _afficher(chemin):
    return ouvrir_vue() if _par_hud() else _ouvrir_visionneuse(chemin)


# ------------------------------------------------------------------ generation

def _nom_fichier(description):
    mots = re.sub(r"[^a-z0-9]+", "-", sans_accents(str(description).lower())).strip("-")
    mots = "-".join(m for m in mots.split("-") if m not in _VIDES)
    mots = "-".join(mots.split("-")[:6]) or "schema"
    return f"{mots}-{datetime.now():%Y%m%d-%H%M%S}"


_VIDES = {"fais", "moi", "le", "la", "les", "un", "une", "des", "de", "du", "d", "l", "schema",
          "dessine", "trace", "genere", "cree", "electronique", "electrique", "circuit", "jarvis"}


def resume_composants(composants):
    """{"ResistorIEC": 2, "NFet": 1} -> « 2 resistances, 1 MOSFET canal N »."""
    morceaux = []
    for nom, n in sorted((composants or {}).items(), key=lambda x: -x[1]):
        libelle = NOMS.get(nom, nom)
        if n > 1 and not libelle.endswith(("s", "x")):
            libelle = " ".join(m + "s" if i == 0 else m for i, m in enumerate(libelle.split(" ", 1)))
        morceaux.append(f"{n} {libelle}")
    return ", ".join(morceaux)


# ------------------------------------------------------------------ KiCad (voie principale)
#
# Le schema est concu dans KiCad, le logiciel d'electronique de reference, par l'agent
# ingenieur (gpt-oss local) avec le pont KiCad de Jarvis (core/kicad.py) : vrais symboles
# des bibliotheques installees, verification electrique (ERC) et export par KiCad lui-meme,
# fichier .kicad_sch ouvrable et transformable en PCB. Tout reste sur le PC. L'ancienne
# voie (le modele ecrit un dessin) ne sert plus que de secours si KiCad manque.

METHODE_KICAD = """Tu concois un schema electronique dans KiCad.
0. Si la demande correspond a un montage de la bibliotheque (NE555 astable ou monostable,
   LED, pont diviseur, regulateur, transistor en interrupteur), appelle appliquer_montage
   avec ses parametres : c'est rapide, juste et verifie. Puis fais le compte rendu (etape 5).
   Sinon, conception libre :
1. Pour chaque circuit integre ou composant non trivial (NE555, LM317, AOP, transistor,
   MCU...), trouve son symbole avec chercher_symbole puis lis ses broches avec
   broches_symbole : n'invente JAMAIS un nom de symbole ni de broche. Symboles courants :
   Device:R, Device:C, Device:C_Polarized, Device:L, Device:LED, Device:D, Device:Q_NPN_BCE,
   Device:Battery, Device:C_Polarized, Device:R_Photo (LDR), Device:R_Potentiometer,
   Device:Transformer_1P_1S, Device:D_Bridge_+-AA, Device:Fuse, Device:Q_NMOS_GDS,
   Switch:SW_Push, Connector:Conn_01x02_Pin (entree secteur ou bornier),
   Relay:JQC-3FF-005-1H (relais 5 V : bobine A1 et A2, contacts 13 et 14 ; s'ils ne pilotent
   rien sur ce schema, mets-les dans non_connectees).
   Polarites : ecris les broches par leur NOM, jamais de tete par numero. Une LED et une
   diode : D1.A (anode) et D1.K (cathode) ; le courant va de A vers K, donc l'anode vers le +.
   Une diode de roue libre : K au + de la bobine, A au transistor. Un condensateur polarise :
   broche 1 = +. Sur un microcontroleur, ne laisse jamais EN, RST ou NRST en l'air : tirage
   au + par 10 kohms. Chaque circuit integre a son 100 nF de decouplage ; un bus 1-Wire ou
   I2C a ses resistances de tirage ; une sortie de MCU pilote une base par une resistance.
2. Calcule chaque valeur avec l'outil calculer, jamais de tete (555 astable :
   f = 1,44 / ((R1 + 2 R2) C) ; resistance de LED : R = (Vcc - Vled) / I). Choisis des
   valeurs normalisees E12/E24, puis VERIFIE avec calculer que la grandeur obtenue (frequence,
   courant, tension) est proche de la cible ; sinon change les valeurs.
3. Ecris la conception COMPLETE comme un vrai montage qui fonctionne : chaque broche de
   chaque composant dans un net (une broche volontairement libre va dans non_connectees),
   chaque net relie au moins deux broches, rails nommes GND, +5V, +9V, +12V... Exemple de
   reference, 555 astable : VCC et RST au +V ; R1 entre +V et DISCH ; R2 entre DISCH et
   THRES ; THRES et TRIG relies a C1, dont l'autre borne est a GND ; CONT a GND par 10 nF ;
   OUT vers la charge (resistance puis LED vers GND) ; GND du 555 a GND.
4. Appelle compiler_schema. Si la revue de conception ou l'ERC signalent des problemes,
   corrige-les TOUS et rappelle compiler_schema, jusqu'a « OK ».
5. Compte rendu : fonction du circuit, valeurs cles avec la grandeur obtenue (ex. 1,02 Hz),
   hypotheses."""


# Composants explicitement demandes -> motif attendu dans les symboles du schema final.
_EXIGENCES = (
    (r"\bldr\b|photo ?resistance|photoresistor", "R_Photo", "une LDR (Device:R_Photo)"),
    (r"transfo", "Transformer", "un transformateur"),
    (r"pont de diodes|redresseur|bridge", "D_Bridge", "un pont de diodes"),
    (r"fusible|\bfuse\b", "Fuse", "un fusible"),
    (r"\bled\b|diode electroluminescente", "LED", "une LED"),
    (r"transistor|\bnpn\b|\bpnp\b|mosfet", "Q_|Transistor_", "un transistor"),
    (r"relais|\brelay\b", "Relay", "un relais"),
    (r"potentiometre|potentiometer", "Potentiometer", "un potentiometre"),
    (r"thermistance|\bntc\b|\bctn\b", "Thermistor", "une thermistance"),
    (r"buzzer|vibreur", "Buzzer", "un buzzer"),
    (r"\b78(05|09|12|15)\b", "78", "le regulateur 78xx demande"),
    (r"\b555\b", "555", "un NE555"),
)


def exigences_manquantes(demande, conception):
    """Composants demandes explicitement mais absents du schema produit."""
    texte = sans_accents(str(demande or "").lower())
    symboles = " ".join(str(c.get("symbole", "")) + " " + str(c.get("valeur", ""))
                        for c in (conception or {}).get("composants", []))
    return [libelle for motif, attendu, libelle in _EXIGENCES
            if re.search(motif, texte) and not re.search(attendu, symboles, re.I)]


def _kicad_possible():
    try:
        from core import agent_ingenieur, kicad
        return kicad.disponible() and agent_ingenieur.disponible()
    except Exception:
        return False


def _svg_produit(journal):
    """Chemin du SVG exporte par KiCad, lu dans les resultats des outils."""
    for _nom, _arguments, resultat in reversed(journal):
        for trouve in re.findall(r"[A-Za-z]:[\\/][^\s\"'<>|*?]+?\.svg|/[^\s\"'<>|*?]+?\.svg", resultat):
            chemin = Path(trouve)
            if chemin.is_file():
                return chemin
    return None


def _livrable_conforme(atelier, description):
    """True si le schema existe, sans erreur, et contient ce qui est demande ; sinon la raison."""
    dernier = atelier.dernier
    if not dernier:
        return "Aucun schema n'a encore ete produit."
    if dernier.get("erreurs"):
        return "Le dernier schema a encore des erreurs ERC."
    manque = exigences_manquantes(description, dernier.get("conception"))
    if manque:
        return ("Le schema ne contient pas tout ce qui est demande : il manque "
                + ", ".join(manque) + ". Fais une conception libre qui les inclut.")
    # Relecture fonctionnelle obligatoire, une fois par version (l'ERC ne voit pas un
    # fusible en parallele, un pont alimente par ses bornes continues, une logique inversee).
    version = id(dernier)
    if getattr(atelier, "relu", None) != version and not dernier.get("calculs"):
        atelier.relu = version
        return RELECTURE
    return True


RELECTURE = (
    "RELECTURE D'INGENIEUR avant livraison. Reprends ta conception net par net et verifie, en "
    "suivant le chemin du courant : (1) le role de chaque composant et s'il est bien en serie ou "
    "en parallele (un fusible ou un interrupteur est EN SERIE avec ce qu'il protege ou coupe, "
    "jamais entre les deux fils de l'alimentation) ; (2) les polarites : anode et cathode des "
    "LED et diodes, + et - des condensateurs polarises ; (3) un pont de diodes recoit "
    "l'alternatif sur ses deux bornes ~ et rend le continu par + et - ; (4) le comportement "
    "demande (ex. la LED s'allume-t-elle bien dans le NOIR et non en plein jour ? fais le "
    "raisonnement pour les deux cas) ; (5) aucun composant inutile ou en l'air. S'il y a la "
    "moindre erreur, corrige et rappelle compiler_schema ; sinon reponds en commencant par "
    "« CONFORME » et explique le fonctionnement en deux phrases.")


_ETAPES_KICAD = {"chercher_symbole": "Recherche des composants", "broches_symbole": "Lecture des broches",
                 "calculer": "Calcul des valeurs", "compiler_schema": "Dessin et controle electrique",
                 "appliquer_montage": "Montage verifie et controle electrique"}


def _modifiable():
    """Un schema courant existe : script SchemDraw, ou conception KiCad."""
    return bool(_SCRIPT["code"] or _SCRIPT.get("conception"))


def _produire_kicad(demande, description, dossier=None):
    """Conception par KiCad. Renvoie la phrase pour Jarvis, ou None pour passer au secours."""
    from core import agent_ingenieur, kicad
    _maj(statut="generation", description=description, message="Conception dans KiCad...",
         debut=time.time(), tentative=0, tentatives=0)
    if _par_hud():
        ouvrir_vue()

    def notifier(etape, outil):
        _maj(tentative=etape, message=f"{_ETAPES_KICAD.get(outil, 'Conception')} (etape {etape})")

    atelier = kicad.AtelierKicad(dossier)
    try:
        resultat = agent_ingenieur.resoudre(
            demande, atelier, methode=METHODE_KICAD, notifier=notifier,
            livrable=lambda: _livrable_conforme(atelier, description))
    except Exception as e:
        LOG.warning("schema: voie KiCad indisponible (%s)", e)
        return None
    svg = (atelier.dernier or {}).get("svg") or _svg_produit(resultat["journal"])
    if svg is None:
        LOG.info("schema: KiCad n'a pas produit de SVG (%s), voie de secours", resultat["texte"][:160])
        return None
    sortie = dossier_sortie()
    sortie.mkdir(parents=True, exist_ok=True)
    cible = sortie / f"{_nom_fichier(description)}.svg"
    shutil.copyfile(svg, cible)
    _SCRIPT.update(code="", description=description, conception=(atelier.dernier or {}).get("conception"))
    erreurs = (atelier.dernier or {}).get("erreurs") or []
    _maj(statut="pret", fichier=cible.name, composants={}, t_pret=time.time(),
         message=(f"Concu dans KiCad : {svg.with_suffix('.kicad_sch').name}"
                  + (f" ({len(erreurs)} point(s) ERC a revoir)" if erreurs else " (ERC : 0 erreur)")))
    LOG.info("schema: KiCad -> %s", cible)
    _afficher(cible)
    dans_kicad = kicad.ouvrir(svg.with_suffix(".kicad_sch"))      # en dernier : au premier plan
    # Compte rendu construit sur les faits (valeurs et calculs reels du schema produit) :
    # le texte libre du modele peut reciter de fausses valeurs.
    compte_rendu = kicad.resume_vocal(atelier.dernier) or re.sub(r"[*_`#]+", "", resultat["texte"]).strip()
    verdict = "verifie par KiCad sans erreur" if not erreurs else f"avec {len(erreurs)} point(s) a revoir"
    ou = "ouvert dans KiCad" if dans_kicad else "affiche"
    return (f"Schema concu dans KiCad, {verdict}, et {ou}. " + compte_rendu)[:900]


def _produire(demande, description, modification=False):
    """Genere (ou modifie), enregistre et affiche. Renvoie la phrase pour Jarvis."""
    if not modification and _kicad_possible():
        phrase = _produire_kicad(demande, description)
        if phrase:
            return phrase
    par_hud = _par_hud()
    _maj(statut="generation", description=description, message="Ecriture du schema SchemDraw...",
         debut=time.time(), tentative=0, tentatives=_tentatives())
    if par_hud:
        ouvrir_vue()                                # la page montre la progression

    def notifier(essai, total):
        _maj(tentative=essai, tentatives=total,
             message="Ecriture du schema SchemDraw..." if essai == 1
             else f"Correction automatique ({essai}/{total})...")

    ok, code, travail, resultat = boucle_generation(demande, notifier)
    try:
        if not ok:
            derniere = (resultat.splitlines() or ["erreur inconnue"])[0]
            if modification and _SCRIPT["code"]:
                _maj(statut="pret", description=_SCRIPT["description"],
                     message=f"Modification impossible ({derniere[:140]}) : le schema precedent reste affiche.")
                return ("Je n'ai pas reussi cette modification ; le schema precedent est toujours "
                        "affiche. Reformule-la plus simplement.")
            _maj(statut="erreur", message=f"Echec : {derniere[:200]}")
            if "ne repond pas" in resultat:
                return "Le modele ne repond pas : " + resultat.split("(", 1)[-1].rstrip(").") + "."
            return ("Je n'ai pas reussi a dessiner ce schema apres plusieurs essais. Reformule en "
                    "citant les composants principaux.")
        sortie = dossier_sortie()
        sortie.mkdir(parents=True, exist_ok=True)
        base = _nom_fichier(description)
        svg = sortie / f"{base}.svg"
        shutil.copyfile(Path(travail) / "schema.svg", svg)
        (sortie / f"{base}.py").write_text(code, encoding="utf-8")   # pour le retravailler
    finally:
        shutil.rmtree(travail, ignore_errors=True)
    _SCRIPT.update(code=code, description=description, conception=None)
    composants = resultat.get("composants") or {}
    relatif = svg.relative_to(RACINE) if svg.is_relative_to(RACINE) else svg
    _maj(statut="pret", fichier=svg.name, composants=composants, t_pret=time.time(),
         message=f"Enregistre : {relatif}")
    LOG.info("schema: %s (%s)", relatif, composants)
    affiche = _afficher(svg)
    liste = resume_composants(composants)
    debut = "Schema modifie" if modification else "Le schema est pret"
    ou = "Il est affiche et" if affiche else "Je n'ai pas pu l'afficher, mais il est"
    reserve = ""
    if resultat.get("avertissement"):
        reserve = (" Le trace n'est pas parfait (quelques fils se croisent) : dis « nettoie le "
                   "trace » ou precise une modification et je l'ameliore.")
    return (f"{debut} : {liste}. {ou} enregistre dans {relatif.parent}.{reserve} "
            "Tu peux me demander une modification.")


def _occupe():
    with _VERROU:
        return _ETAT["statut"] == "generation"


# ------------------------------------------------------------------ outils vocaux

@outil(
    nom="dessiner_schema",
    description="Dessine un VRAI schema electronique (symboles normalises : resistances, "
                "condensateurs, diodes, transistors bipolaires, MOSFET, IGBT, amplis op, "
                "transformateurs...) a partir d'une description, l'enregistre en SVG dans "
                "output/schemas et l'affiche. Pour 'fais-moi le schema d'une commande de MOSFET', "
                "'dessine un diviseur de tension', 'schema d'un redressement avec transformateur'. "
                "Pas pour une piece 3D (concevoir_piece) ni une image artistique (generer_image).",
    parametres={
        "type": "object",
        "properties": {
            "description": {"type": "string",
                            "description": "Le circuit demande, avec composants et valeurs connus."},
        },
        "required": ["description"],
    },
    lent=True,
    phrase_attente="Je dessine le schema.",
    final=True,
)
def dessiner_schema(description: str = "", **autres) -> str:
    description = str(description or next((v for v in autres.values() if isinstance(v, str)), "")).strip()
    if not description:
        return "Quel circuit veux-tu que je dessine ?"
    if _occupe():
        return "Je suis deja en train de dessiner un schema, attends qu'il soit pret."
    demande = f"Dessine le schema electronique de : {description}"
    # Valeurs calculees exactement quand c'est possible : le modele dessine, il ne
    # calcule pas (il se trompait sur les ponts diviseurs).
    calcul = _valeurs_calculees(description)
    if calcul:
        demande += ("\n\nValeurs CALCULEES EXACTEMENT, a reporter telles quelles (ne les recalcule "
                    "pas) ; etiquette chaque resistance avec sa valeur et chaque sortie avec sa "
                    "tension obtenue, au bon noeud :\n" + calcul)
    phrase = _produire(demande, description)
    if calcul and phrase.startswith("Le schema est pret"):
        phrase += " Valeurs calculees : " + calcul.replace("\n", " ; ") + "."
    return phrase


def _valeurs_calculees(description):
    from core import calcul
    pont = calcul.pont_dans_phrase(description)
    if not pont:
        return ""
    try:
        return calcul.texte_pont_diviseur(calcul.pont_diviseur(*pont))
    except calcul.ErreurCalcul:
        return ""


@outil(
    nom="modifier_schema",
    description="Modifie le schema electronique affiche : 'ajoute une resistance de pull-up', "
                "'remplace le bipolaire par un MOSFET', 'mets un condensateur de decouplage', "
                "'enleve la LED'. Une nouvelle version est enregistree, l'ancienne est gardee.",
    parametres={
        "type": "object",
        "properties": {
            "instruction": {"type": "string", "description": "La modification demandee."},
        },
        "required": ["instruction"],
    },
    lent=True,
    phrase_attente="Je modifie le schema.",
    final=True,
)
def _modifier_dans_kicad(instruction):
    """Repart de la conception KiCad courante : memes reperes, meme revue electrique. La
    nouvelle version a son propre dossier, la precedente reste intacte."""
    from core import kicad
    demande = ("Schema KiCad actuel, conception complete :\n"
               + json.dumps(_SCRIPT["conception"], ensure_ascii=False)
               + f"\nModification demandee : {instruction}\nGarde tout le reste du circuit, ses "
               "reperes et ses valeurs. Applique la modification a cette conception, puis appelle "
               "compiler_schema avec la conception complete.")
    description = f"{_SCRIPT['description']} — {instruction}"
    version = Path(kicad.DOSSIER_SORTIE) / datetime.now().strftime("version-%Y%m%d-%H%M%S")
    phrase = _produire_kicad(demande, description, version)
    if phrase:
        return phrase
    _maj(statut="pret", description=_SCRIPT["description"],
         message="Modification impossible : le schema precedent reste en place.")
    return ("Je n'ai pas reussi cette modification ; le schema precedent est intact. "
            "Reformule-la plus simplement.")


def modifier_schema(instruction: str = "", **autres) -> str:
    instruction = str(instruction or next((v for v in autres.values() if isinstance(v, str)), "")).strip()
    if not _modifiable():
        return "Il n'y a pas encore de schema a modifier. Decris d'abord le circuit."
    if not instruction:
        return "Quelle modification veux-tu sur le schema ?"
    if _occupe():
        return "Je suis deja en train de dessiner un schema, attends qu'il soit pret."
    if _SCRIPT.get("conception"):
        return _modifier_dans_kicad(instruction)
    demande = (f"Schema actuel ({_SCRIPT['description']}), script SchemDraw :\n"
               f"```python\n{_SCRIPT['code']}```\n"
               f"Modification demandee : {instruction}\n"
               "Garde tout le reste du circuit, ses reperes et ses valeurs. Renvoie le script "
               "complet modifie.")
    description = f"{_SCRIPT['description']} — {instruction}"
    return _produire(demande, description, modification=True)


@outil(
    nom="afficher_schemas",
    description="Ouvre la vue des schemas electroniques (dernier schema et galerie des "
                "precedents). Pour 'montre-moi le schema', 'affiche mes schemas'.",
    final=True,
)
def afficher_schemas() -> str:
    noms = galerie()
    if not noms:
        return "Je n'ai encore dessine aucun schema."
    with _VERROU:
        if not _ETAT["fichier"]:
            _ETAT.update(fichier=noms[0], statut="pret")
            _ETAT["version"] += 1
    chemin = dossier_sortie() / (_ETAT["fichier"] or noms[0])
    if not _afficher(chemin):
        return "Je n'ai pas pu ouvrir la vue des schemas."
    return f"J'affiche les schemas : {len(noms)} enregistre{'s' if len(noms) > 1 else ''}."


# ------------------------------------------------------------------ routage sans LLM

_ELEC = ("resistance", "condensateur", "capacite", "transistor", "mosfet", "igbt", "bipolaire",
         " npn", " pnp", "diode", " led", "zener", "transfo", "redress", "pont de diodes", "ampli",
         " aop", "diviseur de tension", "pont diviseur", "filtre rc", "filtre passe", "regulateur",
         " 555", "hacheur", "buck", "boost", "pull up", "pull down", "relais", "optocoupleur",
         "oscillateur", "comparateur", "inductance", "bobine", "decouplage", "quartz", "fusible",
         "potentiometre", "thyristor", "triac", "photodiode", "phototransistor")
# Mots generiques : ne suffisent qu'avec le mot « schema » (« fais le montage de la video »).
_GENERIQUES = ("circuit", "montage", "electrique", "electronique", "cablage")
_NOUVEAU = re.compile(r"\b(schema|schemas)\b|^(dessine|trace|genere|cree|fais)\b")
_MODIF = re.compile(r"^(?:et |puis |maintenant |sur le schema )?(ajoute|rajoute|mets|met|place|"
                    r"remplace|change|enleve|retire|supprime|inverse|deplace|modifie|double)\b")
_PAS_SCHEMA = ("3d", " piece", " step", " stl", "image", "photo", "illustration", "liste",
               "courses", "note", "agenda", "playlist")


def _plat(phrase):
    texte = re.sub(r"^\s*(hey\s+)?jarvis[\s,:]*", "", str(phrase or ""), flags=re.I)
    return " ".join(re.sub(r"[^a-z0-9]+", " ", sans_accents(texte.lower())).split())


def router_schema(phrase, piece=""):
    texte = _plat(phrase)
    if not texte:
        return None
    enveloppe = f" {texte} "
    if any(m in enveloppe for m in _PAS_SCHEMA):
        return None
    elec = any(m in enveloppe for m in _ELEC) or (
        "schema" in texte and any(m in enveloppe for m in _GENERIQUES))
    if not elec:
        return None
    original = re.sub(r"^\s*(hey\s+)?jarvis[\s,:]*", "", str(phrase or ""), flags=re.I).strip()
    # « ajoute une resistance de pull-up » : vise le schema affiche depuis peu.
    if _MODIF.match(texte) and _modifiable() and time.time() - _ETAT["t_pret"] < DELAI_MODIFICATION:
        return "modifier_schema", {"instruction": original}
    if _NOUVEAU.search(texte) and ("schema" in texte or not _MODIF.match(texte)):
        return "dessiner_schema", {"description": original}
    return None


if __name__ == "__main__":                         # essai sans la voix
    print(dessiner_schema(" ".join(sys.argv[1:]) or "un diviseur de tension 12 V vers 5 V"))
