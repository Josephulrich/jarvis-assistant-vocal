"""Montages de reference verifies : le cablage est juste par construction, les valeurs sont
calculees exactement (series E24/E12), et chaque conception rend la grandeur obtenue.

Un modele de langage (surtout local) se trompe sur le cablage d'un 555 ou d'un regulateur :
il relie une broche a deux noeuds, oublie une masse... Pour les montages classiques, il
choisit donc le montage et ses parametres ; ce module produit la conception complete,
compilee ensuite par le pont KiCad (core/kicad.py). Les circuits hors bibliotheque restent
possibles en conception libre, controlee par la revue de conception.
"""
from core.calcul import ErreurCalcul, formater_nombre, formater_ohms, pont_diviseur, valeur_normalisee

CONDENSATEURS = [1e-9 * v for v in (1, 2.2, 4.7, 10, 22, 47, 100, 220, 470)] + \
                [1e-6 * v for v in (1, 2.2, 4.7, 10, 22, 47, 100, 220, 470)]


def _farads(c):
    for seuil, unite in ((1e-6, "uF"), (1e-9, "nF")):
        if c >= seuil * 0.999:
            return formater_nombre(c / seuil) + unite
    return formater_nombre(c * 1e12) + "pF"


def _ohms(r):
    return formater_ohms(r).replace(" ", "").replace("Ω", "").replace(",", ".") or "0"


def _r_led(vcc, vled=2.0, courant=0.015, chute=0.0):
    tension = vcc - chute - vled
    if tension <= 0.2:
        raise ErreurCalcul(f"{vcc} V ne suffit pas pour une LED de {vled} V.")
    return valeur_normalisee(tension / courant, "E12")


def _rail(v):
    return f"+{formater_nombre(v).replace(',', 'V')}V".replace("VV", "V") if v != int(v) else f"+{int(v)}V"


# ------------------------------------------------------------------ montages

def ne555_astable(frequence=1.0, vcc=9.0, charge="led", couleur_led="rouge"):
    """Oscillateur NE555 : f = 1,44 / ((R1 + 2 R2) C)."""
    frequence, vcc = float(frequence), float(vcc)
    if not 0.01 <= frequence <= 100000 or not 4.5 <= vcc <= 16:
        raise ErreurCalcul("NE555 astable : frequence 0,01 Hz a 100 kHz, alimentation 4,5 a 16 V.")
    r1 = 1000.0
    choix = None
    for c in CONDENSATEURS:                       # R2 entre 10 k et 1 M, au plus juste
        r2 = valeur_normalisee(max(1.0, (1.44 / (frequence * c) - r1) / 2), "E24")
        f = 1.44 / ((r1 + 2 * r2) * c)
        if 10e3 <= r2 <= 1e6 and (choix is None or abs(f - frequence) < abs(choix[2] - frequence)):
            choix = (c, r2, f)
    if choix is None:
        raise ErreurCalcul("Pas de couple R2/C raisonnable pour cette frequence.")
    c, r2, f = choix
    rail = _rail(vcc)
    composants = [
        {"ref": "U1", "symbole": "Timer:NE555P", "valeur": "NE555"},
        {"ref": "R1", "symbole": "Device:R", "valeur": _ohms(r1)},
        {"ref": "R2", "symbole": "Device:R", "valeur": _ohms(r2)},
        {"ref": "C1", "symbole": "Device:C_Polarized" if c >= 1e-6 else "Device:C", "valeur": _farads(c)},
        {"ref": "C2", "symbole": "Device:C", "valeur": "10nF"},
        {"ref": "C3", "symbole": "Device:C", "valeur": "100nF"},          # decouplage
    ]
    connexions = {rail: ["U1.VCC", "U1.RST", "R1.1", "C3.1"], "GND": ["U1.GND", "C1.2", "C2.2", "C3.2"],
                  "DIS": ["U1.DISCH", "R1.2", "R2.1"], "SEUIL": ["U1.THRES", "U1.TRIG", "R2.2", "C1.1"],
                  "CTRL": ["U1.CONT", "C2.1"]}
    details = [f"f = 1,44 / ((R1 + 2 R2) C1) = {formater_nombre(f)} Hz",
               f"rapport cyclique {formater_nombre(100 * (r1 + r2) / (r1 + 2 * r2))} %"]
    if charge == "led":
        r3 = _r_led(vcc, chute=1.7)               # sortie haute du NE555 : ~ Vcc - 1,7 V
        composants += [{"ref": "R3", "symbole": "Device:R", "valeur": _ohms(r3)},
                       {"ref": "D1", "symbole": "Device:LED", "valeur": f"LED {couleur_led}"}]
        connexions.update({"SORTIE": ["U1.OUT", "R3.1"], "LED_A": ["R3.2", "D1.A"]})
        connexions["GND"].append("D1.K")
        details.append(f"R3 = {formater_ohms(r3)} pour ~{formater_nombre((vcc - 3.7) / r3 * 1000)} mA dans la LED")
    else:
        connexions["SORTIE"] = ["U1.OUT"]
        return _avec_sortie_libre(composants, connexions, f"NE555 astable {formater_nombre(f)} Hz", details)
    return {"titre": f"NE555 astable {formater_nombre(f)} Hz", "composants": composants,
            "connexions": connexions}, details


def ne555_monostable(duree=1.0, vcc=9.0, charge="led"):
    """Minuterie NE555 declenchee par un bouton : T = 1,1 R1 C1."""
    duree, vcc = float(duree), float(vcc)
    choix = None
    for c in CONDENSATEURS:
        r1 = valeur_normalisee(duree / (1.1 * c), "E24")
        t = 1.1 * r1 * c
        if 1e3 <= r1 <= 1e6 and (choix is None or abs(t - duree) < abs(choix[2] - duree)):
            choix = (c, r1, t)
    if choix is None:
        raise ErreurCalcul("Pas de couple R/C raisonnable pour cette duree.")
    c, r1, t = choix
    rail = _rail(vcc)
    r3 = _r_led(vcc, chute=1.7)
    conception = {"titre": f"NE555 monostable {formater_nombre(t)} s", "composants": [
        {"ref": "U1", "symbole": "Timer:NE555P", "valeur": "NE555"},
        {"ref": "R1", "symbole": "Device:R", "valeur": _ohms(r1)},
        {"ref": "C1", "symbole": "Device:C_Polarized" if c >= 1e-6 else "Device:C", "valeur": _farads(c)},
        {"ref": "C2", "symbole": "Device:C", "valeur": "10nF"},
        {"ref": "C3", "symbole": "Device:C", "valeur": "100nF"},          # decouplage
        {"ref": "R2", "symbole": "Device:R", "valeur": "10k"},
        {"ref": "SW1", "symbole": "Switch:SW_Push", "valeur": "Depart"},
        {"ref": "R3", "symbole": "Device:R", "valeur": _ohms(r3)},
        {"ref": "D1", "symbole": "Device:LED", "valeur": "LED"}],
        "connexions": {rail: ["U1.VCC", "U1.RST", "R1.1", "R2.1", "C3.1"],
                       "GND": ["U1.GND", "C1.2", "C2.2", "C3.2", "SW1.2", "D1.K"],
                       "SEUIL": ["U1.THRES", "U1.DISCH", "R1.2", "C1.1"], "DECL": ["U1.TRIG", "R2.2", "SW1.1"],
                       "CTRL": ["U1.CONT", "C2.1"], "SORTIE": ["U1.OUT", "R3.1"], "LED_A": ["R3.2", "D1.A"]}}
    return conception, [f"T = 1,1 R1 C1 = {formater_nombre(t)} s", f"LED limitee par R3 = {formater_ohms(r3)}"]


def led(vcc=5.0, tension_led=2.0, courant_ma=15.0, couleur="rouge"):
    """LED et sa resistance de limitation : R = (Vcc - Vled) / I."""
    vcc = float(vcc)
    r = _r_led(vcc, float(tension_led), float(courant_ma) / 1000)
    rail = _rail(vcc)
    i = (vcc - float(tension_led)) / r
    return {"titre": f"LED {couleur} sur {formater_nombre(vcc)} V", "composants": [
        {"ref": "R1", "symbole": "Device:R", "valeur": _ohms(r)},
        {"ref": "D1", "symbole": "Device:LED", "valeur": f"LED {couleur}"}],
        "connexions": {rail: ["R1.1"], "LED_A": ["R1.2", "D1.A"], "GND": ["D1.K"]}}, \
        [f"R = (Vcc - Vled) / I = {formater_ohms(r)}", f"courant {formater_nombre(i * 1000)} mA",
         f"puissance dans R {formater_nombre(i * i * r * 1000)} mW"]


def diviseur(vin=12.0, sorties=(5.0,)):
    """Pont diviseur a une ou plusieurs sorties (valeurs E24, calcul exact)."""
    res = pont_diviseur(float(vin), [float(s) for s in sorties])
    composants, connexions = [], {}
    noeuds = [_rail(float(vin))] + [f"V{formater_nombre(v).replace(',', 'V')}" for v, _o in res["tensions"]] + ["GND"]
    for i, (nom, r, _de, _vers) in enumerate(res["resistances"]):
        composants.append({"ref": nom, "symbole": "Device:R", "valeur": _ohms(r)})
        connexions.setdefault(noeuds[i], []).append(f"{nom}.1")
        connexions.setdefault(noeuds[i + 1], []).append(f"{nom}.2")
    sorties_libres = [n for n in noeuds[1:-1]]
    titre = f"Pont diviseur {formater_nombre(float(vin))} V"
    details = [f"sortie {formater_nombre(v)} V : {formater_nombre(o)} V obtenus" for v, o in res["tensions"]]
    for i, n in enumerate(sorties_libres):                   # une borne de sortie par tension
        composants.append({"ref": f"J{i + 1}", "symbole": "Connector:Conn_01x01_Pin", "valeur": n})
        connexions[n].append(f"J{i + 1}.1")
    composants.append({"ref": f"J{len(sorties_libres) + 1}", "symbole": "Connector:Conn_01x01_Pin", "valeur": noeuds[0]})
    connexions[noeuds[0]].append(f"J{len(sorties_libres) + 1}.1")
    return {"titre": titre, "composants": composants, "connexions": connexions}, details


def regulateur(vin=12.0, vout=5.0):
    """Regulateur lineaire 78xx avec ses condensateurs (0,33 uF en entree, 0,1 uF en sortie)."""
    vin, vout = float(vin), float(vout)
    references = {5.0: "L7805", 9.0: "L7809", 12.0: "L7812", 3.3: "LD1117S33TR_SOT223"}
    symbole = {5.0: "Regulator_Linear:L7805", 9.0: "Regulator_Linear:L7809", 12.0: "Regulator_Linear:L7812",
               3.3: "Regulator_Linear:LD1117S33TR_SOT223"}.get(vout)
    if symbole is None:
        raise ErreurCalcul("Regulateur disponible pour 3,3 V, 5 V, 9 V ou 12 V en sortie.")
    if vin < vout + (1.2 if vout == 3.3 else 2.0):
        raise ErreurCalcul(f"Il faut au moins {vout + 2} V en entree pour un {references[vout]}.")
    entree, sortie = _rail(vin), _rail(vout)
    # numeros de broches propres a chaque boitier (78xx TO-220 : 1 IN, 2 GND, 3 OUT)
    b = {"in": "3", "gnd": "1", "out": "2"} if vout == 3.3 else {"in": "1", "gnd": "2", "out": "3"}
    return {"titre": f"Regulateur {formater_nombre(vin)} V vers {formater_nombre(vout)} V", "composants": [
        {"ref": "U1", "symbole": symbole, "valeur": references[vout]},
        {"ref": "C1", "symbole": "Device:C", "valeur": "330nF"},
        {"ref": "C2", "symbole": "Device:C", "valeur": "100nF"}],
        "connexions": {entree: [f"U1.{b['in']}", "C1.1"], sortie: [f"U1.{b['out']}", "C2.1"],
                       "GND": [f"U1.{b['gnd']}", "C1.2", "C2.2"]}}, \
        [f"chute de tension {formater_nombre(vin - vout)} V : a 0,5 A le regulateur dissipe "
         f"{formater_nombre((vin - vout) * 0.5)} W (radiateur au-dela de ~1 W)"]


def transistor_interrupteur(vcc=12.0, courant_charge_ma=100.0, tension_commande=5.0):
    """Charge commandee par un NPN (BC547 jusqu'a 100 mA, sinon TIP120) : R base calculee."""
    vcc, ic, vcom = float(vcc), float(courant_charge_ma) / 1000, float(tension_commande)
    symbole, nom, gain = ("Transistor_BJT:BC547", "BC547", 100) if ic <= 0.1 else ("Transistor_BJT:TIP120", "TIP120", 1000)
    ib = ic / gain * 5                                       # saturation franche : x5
    rb = valeur_normalisee((vcom - (0.7 if gain == 100 else 1.4)) / ib, "E12")
    return {"titre": f"Interrupteur {nom} {formater_nombre(ic * 1000)} mA", "composants": [
        {"ref": "Q1", "symbole": symbole, "valeur": nom},
        {"ref": "R1", "symbole": "Device:R", "valeur": _ohms(rb)},
        {"ref": "R2", "symbole": "Device:R", "valeur": "100k"},
        {"ref": "D1", "symbole": "Device:D", "valeur": "1N4148"},
        {"ref": "J1", "symbole": "Connector:Conn_01x02_Pin", "valeur": "Charge"},
        {"ref": "J2", "symbole": "Connector:Conn_01x01_Pin", "valeur": "Commande"}],
        "connexions": {_rail(vcc): ["J1.1", "D1.K"], "CHARGE": ["J1.2", "D1.A", "Q1.C"],
                       "CMD": ["J2.1", "R1.1"], "BASE": ["R1.2", "R2.1", "Q1.B"], "GND": ["Q1.E", "R2.2"]}}, \
        [f"R base = {formater_ohms(rb)} (courant de base x5 pour saturer)", "diode de roue libre pour une charge inductive"]


def _avec_sortie_libre(composants, connexions, titre, details):
    composants.append({"ref": "J1", "symbole": "Connector:Conn_01x01_Pin", "valeur": "Sortie"})
    connexions["SORTIE"].append("J1.1")
    return {"titre": titre, "composants": composants, "connexions": connexions}, details


MONTAGES = {
    "ne555_astable": (ne555_astable, "oscillateur / clignotant NE555 : frequence (Hz), vcc (V), charge 'led' ou 'aucune'"),
    "ne555_monostable": (ne555_monostable, "minuterie NE555 a bouton : duree (s), vcc (V)"),
    "led": (led, "LED + resistance : vcc (V), tension_led (V), courant_ma, couleur"),
    "diviseur": (diviseur, "pont diviseur : vin (V), sorties (liste de V)"),
    "regulateur": (regulateur, "regulateur lineaire 78xx : vin (V), vout (3.3, 5, 9 ou 12 V)"),
    "transistor_interrupteur": (transistor_interrupteur,
                                "charge commandee par transistor NPN : vcc (V), courant_charge_ma, tension_commande (V)"),
}


def concevoir(nom, parametres=None):
    """(conception, details) du montage `nom`. Leve ErreurCalcul si les parametres sont faux."""
    if nom not in MONTAGES:
        raise ErreurCalcul(f"Montage inconnu « {nom} ». Montages : {', '.join(MONTAGES)}.")
    fonction = MONTAGES[nom][0]
    import inspect
    acceptes = set(inspect.signature(fonction).parameters)
    return fonction(**{k: v for k, v in (parametres or {}).items() if k in acceptes})
