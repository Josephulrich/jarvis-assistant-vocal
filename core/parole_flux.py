"""Parole en flux : Jarvis commence a parler des la premiere phrase generee.

Le LLM envoie son texte par fragments (streaming). On le decoupe en phrases et
chaque phrase part a la voix sans attendre la suite. Deux fils de travail :
l'un synthetise la phrase suivante pendant que l'autre joue la courante, pour
enchainer sans blanc.

Les garde-fous de la reponse finale s'appliquent phrase par phrase, AVANT de
parler :
  - la premiere phrase perd ses amorces artificielles (« Un instant… ») ;
  - si aucun outil n'a ete execute et qu'une phrase pretend une action
    (« c'est fait »), on se tait a partir de cette phrase (core.honnetete) :
    rien de faux n'est prononce, l'appelant dira l'aveu.
"""
import logging
import queue
import re
import threading
import time

from core import honnetete
from core.util import ANNONCE_CODE, nettoyer_reponse_vocale

LOG = logging.getLogger("jarvis.parole_flux")

# Une phrase = jusqu'a une ponctuation finale suivie d'un blanc, ou une fin de ligne.
# Le blanc obligatoire evite de couper « 3.5 » ou « etc.) » au milieu.
_FIN_PHRASE = re.compile(r"(.+?(?:[.!?…]+(?=\s)|\n))", re.S)
_MIN_CARACTERES = 2


class FiltreCode:
    """Retire du flux les blocs ``` : un bloc de code s'affiche, il ne se lit pas. La
    marque ``` peut arriver coupee entre deux fragments : on en garde la fin en reserve."""

    def __init__(self):
        self._attente = ""
        self._dans_code = False
        self.vu = False                # un bloc a ete retire : a annoncer une fois

    def filtrer(self, fragment):
        texte, sortie = self._attente + (fragment or ""), []
        self._attente = ""
        while texte:
            debut, marque = texte.find("```"), len("```")
            if debut < 0:
                reserve = len(texte) - len(texte.rstrip("`"))
                self._attente = texte[len(texte) - reserve:] if reserve else ""
                if not self._dans_code:
                    sortie.append(texte[:len(texte) - reserve])
                break
            if not self._dans_code:
                sortie.append(texte[:debut])
                self.vu = True
            self._dans_code = not self._dans_code
            texte = texte[debut + marque:]
        return "".join(sortie)


class DecoupeurPhrases:
    """Accumule des fragments et rend les phrases completes au fil de l'eau."""

    def __init__(self):
        self._tampon = ""
        self._code = FiltreCode()
        self._annonce_faite = False

    def ajouter(self, fragment):
        self._tampon += self._code.filtrer(fragment)
        phrases = []
        while True:
            trouve = _FIN_PHRASE.match(self._tampon)
            if not trouve:
                break
            phrase = trouve.group(1)
            self._tampon = self._tampon[len(phrase):]
            if len(phrase.strip()) >= _MIN_CARACTERES:
                phrases.append(phrase.strip())
        if self._code.vu and not self._annonce_faite:
            self._annonce_faite = True
            reste, self._tampon = self._tampon.strip(), ""
            phrases += [reste] if len(reste) >= _MIN_CARACTERES else []
            phrases.append(ANNONCE_CODE)
        return phrases

    def reste(self):
        reste, self._tampon = self._tampon.strip(), ""
        return reste


class ParoleFlux:
    """Recoit les fragments du LLM (callable) et les prononce phrase par phrase.

    preparer(texte) -> audio ou None : synthese (peut etre lente, reseau).
    jouer(texte, audio)            : lecture bloquante (et repli si audio None).
    avant_premiere()               : appele une fois avant la premiere lecture
                                     (ex. attendre la fin de l'accuse de reception).
    outils_executes                : outils deja executes pendant ce tour.
    interrompu()                   : vrai si l'utilisateur a coupe Jarvis.
    """

    def __init__(self, preparer, jouer, outils_executes=0, avant_premiere=None,
                 interrompu=lambda: False):
        self._preparer = preparer
        self._jouer = jouer
        self._outils = outils_executes
        self._avant_premiere = avant_premiere
        self._interrompu = interrompu
        self._decoupeur = DecoupeurPhrases()
        self._a_synthetiser = queue.Queue()
        self._a_jouer = queue.Queue()
        self._debut = time.monotonic()
        self.premier_son = None      # secondes entre la creation et la 1re lecture
        self.phrases_dites = []
        self.suspect = False         # une phrase pretendait une action sans outil
        self._deja_envoye = False
        self._clos = False
        self._fils = [threading.Thread(target=self._synthetiseur, daemon=True),
                      threading.Thread(target=self._lecteur, daemon=True)]
        for fil in self._fils:
            fil.start()

    # -- entree : fragments du LLM --
    def __call__(self, fragment):
        for phrase in self._decoupeur.ajouter(fragment):
            self._envoyer(phrase)

    def _envoyer(self, phrase):
        if self.suspect or self._interrompu():
            return
        if not self._deja_envoye:
            phrase = nettoyer_reponse_vocale(phrase)
            if not phrase:
                return
        if self._outils == 0 and honnetete.affirme_une_action(phrase):
            LOG.warning("phrase retenue (action annoncee sans outil) : %r", phrase[:120])
            self.suspect = True
            return
        self._deja_envoye = True
        self._a_synthetiser.put(phrase)

    @property
    def a_parle(self):
        """Vrai si au moins une phrase a ete envoyee a la voix."""
        return self._deja_envoye

    # -- fils de travail --
    def _synthetiseur(self):
        while True:
            phrase = self._a_synthetiser.get()
            if phrase is None:
                self._a_jouer.put(None)
                return
            if self._interrompu():
                continue
            try:
                audio = self._preparer(phrase)
            except Exception:
                LOG.exception("synthese en flux en echec")
                audio = None
            self._a_jouer.put((phrase, audio))

    def _lecteur(self):
        premiere = True
        while True:
            element = self._a_jouer.get()
            if element is None:
                return
            if self._interrompu():
                continue
            phrase, audio = element
            if premiere:
                premiere = False
                if self._avant_premiere:
                    try:
                        self._avant_premiere()
                    except Exception:
                        LOG.exception("avant_premiere en echec")
                self.premier_son = time.monotonic() - self._debut
            try:
                self._jouer(phrase, audio)
                self.phrases_dites.append(phrase)
            except Exception:
                LOG.exception("lecture en flux en echec")

    # -- fin --
    def clore(self, prononcer_reste=True):
        """Plus aucun fragment n'arrivera ; ne bloque pas (la parole continue).

        prononcer_reste=False : le texte restant (sans ponctuation finale) est jete,
        par ex. quand l'appel au modele a echoue en cours de route."""
        if self._clos:
            return
        self._clos = True
        reste = self._decoupeur.reste()
        if reste and prononcer_reste:
            self._envoyer(reste)
        self._a_synthetiser.put(None)

    def attendre(self, timeout=None):
        """Attend la fin de la parole deja envoyee."""
        for fil in self._fils:
            fil.join(timeout)

    def terminer(self, prononcer_reste=True):
        """Clot le flux et attend la fin de la parole. Renvoie le texte prononce."""
        self.clore(prononcer_reste)
        self.attendre()
        return " ".join(self.phrases_dites)
