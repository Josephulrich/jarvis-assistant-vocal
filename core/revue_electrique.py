"""Revue electrique d'un schema : les fautes qu'un ERC ne voit pas.

L'ERC de KiCad verifie les types de broches, pas le fonctionnement : une LED a l'envers ou
une diode de roue libre qui court-circuite l'alimentation passent sans erreur, et le modele
se relit mal lui-meme. Ces regles lisent les vraies broches et les rails, comme un
electronicien qui suit le courant. Chaque probleme dit quoi corriger.
"""
import re

MASSES = {"GND", "GNDA", "GNDD", "AGND", "DGND", "VSS", "0V", "GNDPWR"}
_RAIL = re.compile(r"^([+-]?)(\d+)V(\d*)$")
# Rails sans valeur dans leur nom : positifs, tension inconnue.
_POSITIFS = {"VCC", "VDD", "VBUS", "VBAT", "VIN", "V+", "VS"}
# Tension d'alimentation maximale (V) des circuits courants.
_MAXIMUMS = (("ESP32", 3.6), ("ESP8266", 3.6), ("STM32", 3.6), ("RP2040", 3.6), ("nRF52", 3.6),
             ("DS18B20", 5.5), ("ATmega", 5.5), ("ATtiny", 5.5), ("MCP230", 5.5))
_ACTIVATION = {"EN", "CHIP_PU", "NRST", "RST", "RESET", "RUN", "CE"}
_REGULATEUR_FIXE = re.compile(r"(?:78(?:L|M)?(\d{2})|-(\d+(?:\.\d+)?)$)")


def tension(net):
    """Tension d'un rail d'apres son nom, 0.0 pour une masse, None si ce n'est pas un rail."""
    nom = str(net or "").strip().upper()
    if nom in MASSES:
        return 0.0
    trouve = _RAIL.match(nom)
    if trouve:
        signe = -1 if trouve[1] == "-" else 1
        return signe * float(f"{trouve[2]}.{trouve[3] or 0}")
    return None


def est_positif(net):
    t = tension(net)
    return (t is not None and t > 0) or str(net or "").strip().upper() in _POSITIFS


def est_masse(net):
    return str(net or "").strip().upper() in MASSES


def _propre(nom):
    return re.sub(r"[~{}/ ]", "", str(nom or "")).upper()


class Circuit:
    """Lecture du schema : quelle broche sur quel net."""

    def __init__(self, composants, net_de):
        self.composants, self.net_de = composants, net_de
        self.membres = {}
        for (ref, numero, _unite), net in net_de.items():
            self.membres.setdefault(net, set()).add((ref, numero))

    def net(self, ref, *noms):
        """Net de la premiere broche de `ref` nommee ainsi (nom ou numero)."""
        for nom in noms:
            for p in self.composants[ref]["broches"]:
                if _propre(p["nom"]) == _propre(nom) or p["numero"] == nom:
                    trouve = self.net_de.get((ref, p["numero"], p["unite"]))
                    if trouve is not None:
                        return trouve
        return None

    def de_type(self, *motifs):
        return [r for r, c in self.composants.items() if any(m in c["lib_id"] for m in motifs)]

    def refs_du_net(self, net):
        return {ref for ref, _ in self.membres.get(net, ())}

    def bornes(self, ref):
        """Les deux nets d'un composant a deux broches."""
        return {self.net_de.get((ref, p["numero"], p["unite"])) for p in self.composants[ref]["broches"]}


def _circuits_integres(c):
    return [r for r, comp in c.composants.items() if r[0] == "U" and len(
        {p["numero"] for p in comp["broches"]}) > 2]


def _condensateurs(c):
    return c.de_type("Device:C", "Device:CP")


def _leds(c):
    defauts = []
    for ref in c.de_type("LED"):
        anode, cathode = c.net(ref, "A"), c.net(ref, "K")
        if est_masse(anode) or est_positif(cathode):
            defauts.append(f"{ref} (LED) est a l'envers : l'anode A va vers le + et la cathode K "
                           f"vers la masse (ici A = {anode}, K = {cathode})")
        elif est_positif(anode) and est_masse(cathode):
            defauts.append(f"{ref} (LED) est directement sur l'alimentation : "
                           "il faut une resistance en serie")
    return defauts


def _diodes(c):
    defauts = []
    bobines = c.de_type("Relay:", "Device:L")
    for ref in c.de_type("Device:D", "Diode:"):
        if any(m in c.composants[ref]["lib_id"] for m in ("Bridge", "LED", "Zener", "D_Z", "TVS")):
            continue
        anode, cathode = c.net(ref, "A"), c.net(ref, "K")
        if est_positif(anode) and est_masse(cathode):
            defauts.append(f"{ref} court-circuite l'alimentation : passante de {anode} vers {cathode}")
        for bobine in bobines:
            if {anode, cathode} <= _nets_bobine(c, bobine) and est_positif(anode):
                defauts.append(f"{ref} (roue libre) est a l'envers : sa cathode K va au + de la "
                               f"bobine {bobine} ; montee ainsi, elle court-circuite {anode} des "
                               "que le transistor conduit")
    for relais in c.de_type("Relay:"):
        nets = _nets_bobine(c, relais)
        if len(nets) != 2:                      # bobine illisible sur ce symbole : on ne juge pas
            continue
        if not any({c.net(d, "A"), c.net(d, "K")} == nets for d in c.de_type("Device:D", "Diode:")):
            defauts.append(f"la bobine du relais {relais} n'a pas de diode de roue libre : "
                           "la surtension detruirait le transistor")
    return defauts


def _nets_bobine(c, ref):
    if "Relay:" in c.composants[ref]["lib_id"]:
        return {c.net(ref, "A1"), c.net(ref, "A2")} - {None}
    return c.bornes(ref) - {None}


def _polarises(c):
    defauts = []
    for ref in c.de_type("C_Polarized", "Device:CP"):
        plus, moins = c.net(ref, "1"), c.net(ref, "2")
        if est_masse(plus) or est_positif(moins):
            defauts.append(f"{ref} (condensateur polarise) est a l'envers : sa broche 1 (+) va "
                           f"vers le + (ici 1 = {plus}, 2 = {moins})")
    return defauts


def _transistors(c):
    defauts = []
    for ref in c.de_type("Q_NPN", "Q_PNP"):
        npn = "NPN" in c.composants[ref]["lib_id"]
        emetteur, base = c.net(ref, "E"), c.net(ref, "B")
        if (npn and est_positif(emetteur)) or (not npn and est_masse(emetteur)):
            defauts.append(f"{ref} : emetteur sur {emetteur}, montage a l'envers pour un "
                           f"{'NPN' if npn else 'PNP'}")
        voisins = c.refs_du_net(base) - {ref}
        if any(r in _circuits_integres(c) for r in voisins) and not any(r[0] == "R" for r in voisins):
            defauts.append(f"la base de {ref} est pilotee sans resistance : "
                           "il faut limiter le courant de base")
    return defauts


def _regulateurs(c):
    defauts = []
    for ref, comp in c.composants.items():
        noms = {_propre(p["nom"]) for p in comp["broches"]}
        if "Regulator" not in comp["lib_id"] or not {"VI", "VO"} <= noms:
            continue
        entree, sortie = tension(c.net(ref, "VI")), tension(c.net(ref, "VO"))
        if entree is not None and sortie is not None and entree <= sortie:
            defauts.append(f"{ref} : l'entree VI ({entree:g} V) doit etre au-dessus de la sortie "
                           f"VO ({sortie:g} V) ; verifie le sens du regulateur")
        fixe = _REGULATEUR_FIXE.search(comp["lib_id"].split(":")[-1].split("_")[0])
        voulu = float(fixe[1] or fixe[2]) if fixe else None
        if voulu is not None and sortie is not None and abs(sortie - voulu) > 0.05:
            defauts.append(f"{ref} sort {voulu:g} V mais sa sortie est sur un rail de {sortie:g} V")
    return defauts


def _alimentations(c, non_connectees):
    defauts = []
    libres = {_cle_broche(rb) for rb in non_connectees}
    for ref in _circuits_integres(c):
        comp = c.composants[ref]
        maximum = next((v for m, v in _MAXIMUMS if m.lower() in comp["lib_id"].lower()), None)
        rails = {c.net_de.get((ref, p["numero"], p["unite"])) for p in comp["broches"]
                 if p["type"] == "power_in"}
        for rail in rails:
            t = tension(rail)
            if maximum is not None and t is not None and t > maximum:
                defauts.append(f"{ref} est alimente en {t:g} V : il accepte {maximum:g} V au maximum")
            if est_positif(rail) and not _decouple(c, rail):
                defauts.append(f"le rail {rail} de {ref} n'a pas de condensateur de decouplage vers la masse")
        for p in comp["broches"]:
            declaree = (ref, _propre(p["nom"])) in libres or (ref, _propre(p["numero"])) in libres
            if _propre(p["nom"]) in _ACTIVATION and declaree:
                defauts.append(f"{ref}.{p['nom']} est laissee en l'air : le circuit peut ne pas "
                               "demarrer, tire-la au + par une resistance")
    return defauts


def _cle_broche(rb):
    ref, _, nom = str(rb).partition(".")
    return ref, _propre(nom)


def _decouple(c, rail):
    return any(rail in c.bornes(ref) and any(est_masse(n) for n in c.bornes(ref))
               for ref in _condensateurs(c))


def _tirages(c):
    defauts = []
    for ref in _circuits_integres(c):
        for p in c.composants[ref]["broches"]:
            if _propre(p["nom"]) not in ("DQ", "SDA", "SCL"):
                continue
            net = c.net_de.get((ref, p["numero"], p["unite"]))
            if net is None:
                continue
            tirage = any(r[0] == "R" and any(est_positif(n) for n in c.bornes(r))
                         for r in c.refs_du_net(net))
            if not tirage:
                defauts.append(f"{ref}.{p['nom']} : le bus {net} a besoin d'une resistance de tirage au +")
    return sorted(set(defauts))


def verifier(composants, net_de, non_connectees=()):
    """Liste des fautes de conception, en clair ; vide si le schema tient debout."""
    c = Circuit(composants, net_de)
    return (_leds(c) + _diodes(c) + _polarises(c) + _transistors(c) + _regulateurs(c)
            + _alimentations(c, non_connectees) + _tirages(c))
