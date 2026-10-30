"""Reveil par double claquement de mains (clap-clap), en plus de « Hey Jarvis ».

Aucune IA, aucun modele : simple analyse du niveau sonore du micro.

Principe
--------
Jarvis lit deja le micro par blocs de 80 ms (16 kHz) pour le mot de reveil ; chaque
bloc est AUSSI donne a ce detecteur, qui le decoupe en tranches de 10 ms et suit
leur niveau de crete (valeur absolue max, de 0 a 1) :

  1. un CLAP commence quand une tranche depasse SEUIL_CLAP, ET est nettement plus
     forte que le bruit de fond de la piece (FACTEUR_FOND fois son niveau moyen) ;
  2. il se termine quand le son retombe (sous la moitie du seuil, ou au niveau du
     bruit de fond dans une piece bruyante) ;
  3. il n'est compte comme clap que s'il est :
       - BREF (moins de DUREE_MAX_CLAP) : une voix ou une musique durent plus ;
       - a ATTAQUE SECHE (ATTAQUE_MIN) : un clap passe du silence a son maximum en
         moins de 10 ms, une voix (meme un rire) monte plus progressivement ;
       - BRILLANT (BRILLANCE_MIN) : un clap est un bruit aigu large bande, la voix
         concentre son energie dans les graves. Mesure sans FFT : rapport entre la
         variation d'un echantillon au suivant et le niveau (eleve = aigu) ;
  4. deux claps espaces de ECART_MIN a ECART_MAX secondes = reveil.

Reglage : modifie les constantes ci-dessous, ou surcharge-les dans config.yaml
(section « clap: »), puis relance Jarvis. Pour calibrer en voyant les niveaux :

    uv run python -m core.clap_detector

(Jarvis arrete), puis claque des mains et parle : les pics s'affichent en direct.
"""
import logging
import time

import numpy as np

LOG = logging.getLogger("jarvis.clap")

# ======================================================================== REGLAGES
# Niveau de crete (0 a 1) a partir duquel un son PEUT etre un clap.
#   Ca ne se declenche pas assez -> baisse-le (ex. 0.20).
#   Ca se declenche tout seul (porte, objet pose, voix forte) -> monte-le (ex. 0.45).
# Calibre sur le micro Realtek : claps 0.37-0.86 (le 2e clap est souvent plus faible).
# La voix depasse parfois ce niveau, mais l'attaque (ci-dessous) l'ecarte.
SEUIL_CLAP = 0.30

# Attaque : combien de fois plus fort que les 10 ms precedentes doit etre le debut
# du son. Mesure : claps x9 a x58, voix et toux x1.2 a x1.7 -> c'est LE critere qui
# separe le mieux. Un rire ou une toux pris pour un clap -> monte-le (5, 6).
ATTAQUE_MIN = 4.0

# Brillance minimale (0 = son tres grave, ~1.4 = bruit blanc). Voix ~0.1-0.5,
# clap ~0.6-1.3. Mesure : claps 0.73-1.21, toux jusqu'a 0.61. Critere secondaire.
BRILLANCE_MIN = 0.55

# Le clap doit etre FACTEUR_FOND fois plus fort que le bruit de fond moyen de la piece.
# Monte-le si une piece bruyante (ventilateur, musique) declenche des faux claps.
FACTEUR_FOND = 6.0

# Duree maximale d'un clap (secondes), resonance de la piece comprise (mesure : 40 a
# 140 ms). Au-dela, c'est une voix ou une musique.
DUREE_MAX_CLAP = 0.25

# Ecart entre les deux claps (secondes) : clap-clap entre ECART_MIN et ECART_MAX.
ECART_MIN = 0.10
ECART_MAX = 0.60

# Pause apres un reveil par clap (secondes) : evite un second reveil immediat.
PAUSE_APRES_REVEIL = 1.5
# =================================================================================

TAUX = 16000                     # taux des blocs fournis par jarvis.py
TRANCHE = 160                    # 10 ms a 16 kHz


def _console(message):
    print(f"  [clap] {message}", flush=True)


class DetecteurClap:
    """Detecteur sans etat global : un objet par micro. Le temps est compte en
    echantillons recus (pas d'horloge), ce qui le rend previsible et testable."""

    def __init__(self, seuil=None, facteur_fond=None, duree_max=None,
                 ecart_min=None, ecart_max=None, pause=None, attaque_min=None,
                 brillance_min=None, bavard=True, detail=False):
        self.seuil = SEUIL_CLAP if seuil is None else float(seuil)
        self.facteur_fond = FACTEUR_FOND if facteur_fond is None else float(facteur_fond)
        self.duree_max = DUREE_MAX_CLAP if duree_max is None else float(duree_max)
        self.ecart_min = ECART_MIN if ecart_min is None else float(ecart_min)
        self.ecart_max = ECART_MAX if ecart_max is None else float(ecart_max)
        self.pause = PAUSE_APRES_REVEIL if pause is None else float(pause)
        self.attaque_min = ATTAQUE_MIN if attaque_min is None else float(attaque_min)
        self.brillance_min = BRILLANCE_MIN if brillance_min is None else float(brillance_min)
        self.bavard = bavard          # claps et reveils dans la console
        self.detail = detail          # + chaque son rejete et pourquoi (calibration)
        self.reinitialiser()

    @classmethod
    def depuis_config(cls, **options):
        """Constantes du fichier, surchargees par la section « clap: » de config.yaml."""
        from core.config import reglage
        return cls(seuil=reglage("clap.seuil", None),
                   facteur_fond=reglage("clap.facteur_fond", None),
                   duree_max=reglage("clap.duree_max", None),
                   ecart_min=reglage("clap.ecart_min", None),
                   ecart_max=reglage("clap.ecart_max", None),
                   pause=reglage("clap.pause_apres_reveil", None),
                   attaque_min=reglage("clap.attaque_min", None),
                   brillance_min=reglage("clap.brillance_min", None),
                   **options)

    def reinitialiser(self):
        """Oublie tout (a appeler apres un reveil : l'audio de la conversation
        n'est pas vu par le detecteur, le temps « saute »)."""
        self.temps = 0.0             # secondes d'audio analysees
        self.fond = 0.01             # niveau de crete moyen du bruit de fond
        self.debut_son = None        # debut du son fort en cours
        self.calme_depuis = None     # debut du retour au calme pendant ce son
        self.pic_son = 0.0           # crete max du son en cours
        self.premier_clap = None     # instant du 1er clap en attente de son 2e
        self.pause_jusqu_a = 0.0
        self.crete_prec = 0.0        # crete de la tranche precedente (pour l'attaque)
        self.attaque = 0.0           # attaque du son en cours
        self.brillance_son = 0.0     # brillance max des 30 premieres ms du son en cours
        self.tranches_son = 0

    def analyser(self, bloc):
        """Analyse un bloc audio mono float32 (16 kHz). Vrai si double clap detecte."""
        bloc = np.asarray(bloc, dtype=np.float32).reshape(-1)
        reveil = False
        for debut in range(0, len(bloc) - TRANCHE + 1, TRANCHE):
            tranche = bloc[debut:debut + TRANCHE]
            if self._tranche(float(np.max(np.abs(tranche))), brillance(tranche)):
                reveil = True
        return reveil

    # -------------------------------------------------------------- interne

    def _tranche(self, crete, eclat=0.0):
        try:
            return self._tranche_interne(crete, eclat)
        finally:
            self.crete_prec = crete

    def _tranche_interne(self, crete, eclat):
        t = self.temps
        self.temps += TRANCHE / TAUX

        # Le 1er clap expire si le 2e n'arrive pas a temps.
        if self.premier_clap is not None and t - self.premier_clap > self.ecart_max:
            self.premier_clap = None
            if self.bavard:
                _console("clap seul, ignore (pas de 2e clap a temps)")

        fort = crete >= self.seuil and crete >= self.facteur_fond * self.fond

        if self.debut_son is None:
            if fort:
                self.debut_son, self.calme_depuis, self.pic_son = t, None, crete
                # Attaque : ce debut compare aux 10 ms d'avant (ou au bruit de fond).
                self.attaque = crete / max(self.crete_prec, self.fond, 0.005)
                self.brillance_son, self.tranches_son = eclat, 1
            else:
                # Le bruit de fond ne suit que les moments calmes (moyenne lente).
                self.fond = 0.98 * self.fond + 0.02 * max(crete, 0.001)
            return False

        # Un son fort est en cours : on attend qu'il retombe, sous la moitie du seuil
        # ou, dans une piece bruyante, au niveau du bruit de fond (sinon il ne
        # « finirait » jamais et aucun clap ne serait compte).
        self.pic_son = max(self.pic_son, crete)
        self.tranches_son += 1
        if self.tranches_son <= 3:
            self.brillance_son = max(self.brillance_son, eclat)
        if crete < max(self.seuil * 0.5, self.fond * 2.0):
            if self.calme_depuis is None:
                self.calme_depuis = t
            if t - self.calme_depuis < 0.03:          # 30 ms de calme pour conclure
                return False
            duree = self.calme_depuis - self.debut_son
            debut, pic = self.debut_son, self.pic_son
            self.debut_son = None
            return self._son_termine(debut, duree, pic)
        self.calme_depuis = None
        if t - self.debut_son > self.duree_max * 3:
            # Son long (voix, musique) : ce n'est pas un clap, et il annule le 1er.
            if self.detail:
                _console(f"son long ignore (pic {self.pic_son:.2f}) : voix ou musique")
            self.debut_son, self.premier_clap = None, None
        return False

    def _son_termine(self, debut, duree, pic):
        mesures = (f"pic {pic:.2f}, duree {duree * 1000:.0f} ms, attaque x{self.attaque:.1f}, "
                   f"brillance {self.brillance_son:.2f}")
        if duree > self.duree_max:
            self.premier_clap = None
            raison = "trop long"
        elif self.attaque < self.attaque_min:
            raison = f"attaque trop douce (< x{self.attaque_min:g}) : voix ?"
        elif self.brillance_son < self.brillance_min:
            raison = f"son trop grave (brillance < {self.brillance_min:g}) : voix ?"
        else:
            raison = ""
        if raison:
            if self.detail:
                _console(f"son ignore ({mesures}) : {raison}")
            return False
        if debut < self.pause_jusqu_a:
            if self.detail:
                _console(f"clap ignore ({mesures}) : pause de {self.pause:g} s apres un reveil")
            return False
        if self.premier_clap is not None and self.ecart_min <= debut - self.premier_clap <= self.ecart_max:
            if self.bavard:
                # En calibration (detail), Jarvis ne tourne pas : on le dit clairement.
                _console(f"Clap 2 detecte ({mesures}, ecart {debut - self.premier_clap:.2f} s), "
                         + ("double clap reconnu -> Jarvis se reveillerait (calibration : "
                            "Jarvis n'est pas lance ici)" if self.detail else "reveil JARVIS"))
            LOG.info("reveil par double clap (%s)", mesures)
            self.premier_clap = None
            self.pause_jusqu_a = debut + self.pause
            return True
        self.premier_clap = debut
        if self.bavard:
            _console(f"Clap 1 detecte ({mesures})")
        return False


def brillance(tranche):
    """Indice d'aigus d'une tranche, sans FFT : variation moyenne d'un echantillon au
    suivant rapportee au niveau. ~0.1 pour une voix grave, ~1.4 pour un bruit blanc."""
    x = np.asarray(tranche, dtype=np.float64)
    niveau = float(np.sqrt(np.mean(x * x)))
    if niveau < 1e-4:
        return 0.0
    return float(np.sqrt(np.mean(np.diff(x) ** 2))) / niveau


# ============================================================ calibration autonome

def calibrer(secondes=60.0):
    """Ecoute le micro et affiche chaque pic sonore, les claps et les doubles claps.
    A lancer Jarvis arrete : uv run python -m core.clap_detector"""
    import sounddevice as sd
    from core.config import reglage

    micro = reglage("audio.micro", None)
    detecteur = DetecteurClap.depuis_config(detail=True)
    try:
        sd.check_input_settings(device=micro, samplerate=TAUX, channels=1, dtype="float32")
        taux = TAUX
    except Exception:
        taux = int(sd.query_devices(micro, "input")["default_samplerate"])
    print(f"Micro : {sd.query_devices(micro, 'input')['name']} ({taux} Hz)")
    print(f"Seuil : {detecteur.seuil:.2f}   attaque min : x{detecteur.attaque_min:g}   "
          f"brillance min : {detecteur.brillance_min:g}   facteur fond : {detecteur.facteur_fond:g}")
    print("Claque des mains (simple puis double), parle, ris, tousse... Ctrl+C pour finir.")
    print("Chaque son fort affiche ses mesures et son verdict (clap, ou ignore et pourquoi).\n")
    bloc_capture = int(1280 * taux / TAUX)
    fin = time.monotonic() + secondes
    with sd.InputStream(samplerate=taux, channels=1, dtype="float32", device=micro,
                        blocksize=bloc_capture) as flux:
        try:
            while time.monotonic() < fin:
                bloc, _ = flux.read(bloc_capture)
                mono = bloc[:, 0]
                if taux != TAUX:
                    from math import gcd
                    from scipy.signal import resample_poly
                    g = gcd(TAUX, taux)
                    mono = resample_poly(mono, TAUX // g, taux // g).astype(np.float32)
                # Chaque bruit notable est affiche avec son niveau, pour comparer
                # tes claps (doivent depasser le seuil) a ta voix (doit rester dessous).
                crete = float(np.max(np.abs(mono)))
                if crete >= detecteur.seuil * 0.4:
                    print(f"  pic {crete:.2f} {'#' * int(crete * 50):<50} "
                          f"{'<- au-dessus du seuil' if crete >= detecteur.seuil else ''}")
                detecteur.analyser(mono)      # affiche « Clap 1 / Clap 2 ... reveil »
        except KeyboardInterrupt:
            pass
    print("\nRepere : compare les mesures de tes claps a celles de ta voix / ton rire / ta toux.")
    print("Faux reveils -> monte SEUIL_CLAP, ATTAQUE_MIN ou BRILLANCE_MIN (le critere qui les")
    print("separe le mieux) ; claps rates -> baisse celui qui les a rejetes (voir « ignore »).")


if __name__ == "__main__":
    calibrer()
