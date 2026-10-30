"""Couper Jarvis a la voix pendant qu'il parle (« stop », « attends », « tais-toi »).

Le micro entend aussi l'enceinte. On connait pourtant EXACTEMENT ce que Jarvis joue :
c'est la reference d'un ANNULEUR D'ECHO (comme en visioconference).

1. Retard enceinte -> micro : estime une fois (correlation des enveloppes a 10 ms sur la
   premiere seconde et demie de parole), puis garde pour la session.
2. Annulation d'echo : un filtre adaptatif (NLMS par blocs, domaine frequentiel, 300 ms
   de reponse : son direct + reverberation de la piece) apprend comment la voix de Jarvis
   arrive au micro et la SOUSTRAIT du signal. Il reste surtout ta voix.
3. Ta voix = ce residu, nettement au-dessus de son niveau habituel quand Jarvis parle
   seul. Deux blocs de 80 ms sur trois suffisent a ouvrir une capture (« stop » ~0,3 s).
4. Le residu capture (sans la voix de Jarvis) est transcrit par Whisper ; seuls les mots
   d'arret coupent Jarvis. Sa propre voix, soustraite, ne declenche rien.

Le filtre et le retard appris servent aux phrases suivantes (meme piece, meme enceinte).
Tout est en numpy : ~25 FFT de 512 points par bloc de 80 ms.
"""
import numpy as np

TAUX = 16000
BLOC = 1280                                  # bloc micro : 80 ms
N = 256                                      # sous-bloc du filtre : 16 ms
PARTITIONS = 19                              # 19 x 16 ms ~ 300 ms de reponse de la piece
AVANCE = 0.03                                # marge causale : le filtre voit 30 ms « avant » le retard estime
RETARD_MAX = 0.8                              # enceinte Bluetooth : jusqu'a ~0,5 s de latence
BLOCS_CALIBRAGE = 18                         # ~1,4 s de parole de Jarvis pour estimer le retard


def reechantillonner(audio, taux):
    audio = np.asarray(audio)
    if audio.dtype == np.int16:
        audio = audio.astype(np.float32) / 32768.0
    audio = audio.astype(np.float32)
    if taux == TAUX:
        return audio
    x = np.linspace(0, len(audio) - 1, int(len(audio) * TAUX / taux))
    return np.interp(x, np.arange(len(audio)), audio).astype(np.float32)


class AnnuleurEcho:
    """Filtre adaptatif partitionne (PBFDAF, NLMS contraint) : micro - echo estime."""

    def __init__(self, pas=0.3):
        self.pas = pas
        self.W = np.zeros((PARTITIONS, N + 1), dtype=np.complex64)
        self.X = np.zeros((PARTITIONS, N + 1), dtype=np.complex64)
        self.puissance = np.full(N + 1, 1e-6, dtype=np.float32)
        self._ref_prec = np.zeros(N, dtype=np.float32)

    def reinitialiser_entrees(self):
        """Nouvelle phrase : on vide l'historique de reference, on garde le filtre appris."""
        self.X[:] = 0
        self._ref_prec[:] = 0

    def traiter(self, micro, ref, adapter=1.0):
        """Un sous-bloc de N echantillons. Renvoie (residu, echo estime)."""
        trame = np.concatenate([self._ref_prec, ref])
        self._ref_prec = ref.copy()
        self.X = np.roll(self.X, 1, axis=0)
        self.X[0] = np.fft.rfft(trame)
        echo = np.fft.irfft((self.W * self.X).sum(axis=0))[N:].astype(np.float32)
        residu = micro - echo
        # Puissance de reference sur toute la fenetre du filtre (et non le seul dernier
        # sous-bloc) : dans le silence qui suit une phrase, elle ne tombe pas a zero et
        # le filtre ne diverge pas.
        self.puissance = 0.9 * self.puissance + 0.1 * (np.abs(self.X) ** 2).mean(axis=0)
        if adapter > 0 and self.puissance.mean() > 1e-3:
            E = np.fft.rfft(np.concatenate([np.zeros(N, np.float32), residu]))
            gradient = np.conj(self.X) * E / (PARTITIONS * self.puissance + 1e-2)
            # contrainte : seule la premiere moitie de la reponse est gardee (convolution lineaire)
            g = np.fft.irfft(gradient, axis=1)
            g[:, N:] = 0
            self.W += (self.pas * adapter) * np.fft.rfft(g, axis=1).astype(np.complex64)
        return residu, echo


class Detecteur:
    """Une instance par session : le retard et le filtre appris servent aux phrases suivantes."""

    def __init__(self, seuil=6.0, debug=False):
        self.seuil, self.debug = seuil, debug
        self.retard = None
        self.aec = AnnuleurEcho()
        self.reference = np.zeros(0, np.float32)
        self.t0 = 0.0
        self._e_residu, self._e_echo = 0.1, 1.0   # moyennes glissantes sur l'echo seul (residu habituel)
        self.bruit = None                    # plancher de bruit du residu (suivi du minimum)
        self._calibrage = []
        self._position = None                # index de reference du prochain echantillon micro
        self._recents, self._avant, self._capture = [], [], []
        self._silences = 0
        self._voix_suite = 0                 # blocs « voix » d'affilee
        self._dernier_echo = np.zeros(BLOC, np.float32)
        self.rapport = 0.0                   # residu / residu habituel du dernier bloc
        self.pic = 0.0                       # rapport maximal de la capture en cours

    # -------------------------------------------------------------- parole de Jarvis

    def debut(self, audio, taux, t0):
        """Jarvis commence a jouer `audio` (int16 ou float) a l'instant t0 (horloge du micro)."""
        self.reference = reechantillonner(audio, taux)
        self.t0 = t0
        self.aec.reinitialiser_entrees()
        self._calibrage, self._recents, self._avant, self._capture = [], [], [], []
        self._position = None
        self._silences = self._voix_suite = 0
        self.pic = 0.0

    def _segment(self, debut, longueur):
        """Echantillons de reference a partir de l'index `debut` (zeros hors du son joue)."""
        sortie = np.zeros(longueur, np.float32)
        a, b = max(debut, 0), min(debut + longueur, len(self.reference))
        if b > a:
            sortie[a - debut:b - debut] = self.reference[a:b]
        return sortie

    def _estimer_retard(self):
        """Pic de correlation entre l'enveloppe (10 ms) du micro et celle du son joue."""
        trame = TAUX // 100
        micro = np.concatenate([b for _, b in self._calibrage])
        debut = int(round((self._calibrage[0][0] - BLOC / TAUX - self.t0) * TAUX))

        def enveloppe(x):
            n = len(x) // trame
            return np.log(np.sqrt(np.mean(x[:n * trame].reshape(n, trame) ** 2, axis=1)) + 1e-5)

        env_micro = enveloppe(micro)
        meilleur, score = 0.18, -2.0
        for d in np.arange(0.0, RETARD_MAX, 0.005):
            env_ref = enveloppe(self._segment(debut - int(round(d * TAUX)), len(micro)))
            if env_ref.std() < 1e-6 or env_micro.std() < 1e-6:
                continue
            c = float(np.corrcoef(env_micro, env_ref)[0, 1])
            if c > score:
                meilleur, score = float(d), c
        self.retard = meilleur
        if self.debug:
            print(f"  [interruption] retard enceinte -> micro : {meilleur * 1000:.0f} ms (corr. {score:.2f})")
        # Le filtre apprend sur cette premiere seconde et demie (Jarvis seul).
        # 3 passages pour converger des la premiere phrase.
        blocs, self._calibrage = self._calibrage, []
        for _ in range(3):
            self._position = None
            self.aec.reinitialiser_entrees()
            sommes = np.zeros(2)
            for t, bloc in blocs:
                _, e_residu, e_echo, _ = self._annuler(bloc, t, adapter=1.0)
                sommes += (min(e_residu, e_echo), e_echo)
        # Residu mesure sur les blocs memes qui ont servi a apprendre : optimiste. On le
        # majore (x4, et au moins -23 dB) ; il s'affine ensuite sur chaque bloc d'echo seul.
        if sommes[1] > 0:
            self._e_residu, self._e_echo = max(4 * sommes[0], 0.005 * sommes[1]), sommes[1]

    # -------------------------------------------------------------- micro

    def _annuler(self, bloc, t_fin, adapter):
        """Residu (micro - echo estime) d'un bloc de 80 ms, et energies (residu, echo)."""
        if self._position is None:
            self._position = int(round((t_fin - BLOC / TAUX - self.t0 - self.retard + AVANCE) * TAUX))
        ref = self._segment(self._position, BLOC)
        self._position += BLOC
        residus, echos = [], []
        for i in range(0, BLOC, N):
            r, e = self.aec.traiter(bloc[i:i + N], ref[i:i + N], adapter)
            residus.append(r)
            echos.append(e)
        residu, echo = np.concatenate(residus), np.concatenate(echos)
        self._dernier_echo = echo
        return residu, float(np.mean(residu ** 2)), float(np.mean(echo ** 2)), float(np.mean(ref ** 2))

    def bloc(self, bloc, t_fin):
        """Un bloc micro de 80 ms finissant a t_fin. Renvoie le residu a transcrire (ta voix,
        sans celle de Jarvis) quand une parole par-dessus Jarvis vient de se terminer."""
        bloc = np.asarray(bloc, dtype=np.float32)
        if self.retard is None:
            self._calibrage.append((t_fin, bloc))
            if len(self._calibrage) >= BLOCS_CALIBRAGE:
                self._estimer_retard()
            return None
        # Adaptation ralentie quand le residu est grand devant l'echo (toi qui parles,
        # « double parole ») : le filtre n'apprend pas ta voix comme si c'etait de l'echo.
        etat = (self._position, self.aec.X.copy(), self.aec._ref_prec.copy(), self.aec.puissance.copy())
        residu, e_residu, e_echo, e_ref = self._annuler(bloc, t_fin, adapter=0.0)
        # Volume change depuis le dernier apprentissage : le residu garde une copie de la
        # voix de Jarvis, simplement plus forte ou plus faible. On retire d'abord la part
        # du residu proportionnelle a l'echo estime (ta voix, elle, n'y ressemble pas).
        echo = self._dernier_echo
        if e_echo > 0:
            g = float(np.dot(residu, echo) / max(np.dot(echo, echo), 1e-12))
            residu = residu - g * echo
            e_residu = float(np.mean(residu ** 2))
        # Plancher de bruit (souffle du micro, ventilateur) : suit le minimum du residu,
        # redescend aussitot, remonte lentement (+5 % par bloc).
        e_plancher = max(e_residu, 1e-10)
        self.bruit = e_plancher if self.bruit is None else min(self.bruit * 1.05, max(e_plancher, self.bruit * 0.5))
        attendu = self._e_residu / self._e_echo * e_echo + 3 * self.bruit
        self.rapport = e_residu / max(attendu, 1e-12)
        voix = self.rapport > self.seuil and e_residu > 20 * self.bruit
        self._voix_suite = self._voix_suite + 1 if voix else 0
        if self._voix_suite > 20:
            # « Voix » depuis plus d'1,6 s : un mot d'arret est bien plus court. C'est le
            # filtre qui ne colle plus (volume change, enceinte deplacee) : il reapprend.
            voix = False
        if not voix:                                     # echo seul : on rejoue le bloc en apprenant
            self._position, self.aec.X, self.aec._ref_prec, self.aec.puissance = etat
            self._annuler(bloc, t_fin, adapter=1.0)
            if e_echo > 10 * self.bruit:
                self._e_residu = 0.97 * self._e_residu + 0.03 * min(e_residu, e_echo)
                self._e_echo = 0.97 * self._e_echo + 0.03 * e_echo
        if self.debug and voix:
            print(f"  [interruption] voix par-dessus Jarvis (residu x{self.rapport:.1f})")
        self._recents = (self._recents + [voix])[-3:]
        self._avant = (self._avant + [residu])[-3:]
        if self._capture:
            self._capture.append(residu)
            self.pic = max(self.pic, self.rapport)
            self._silences = 0 if voix else self._silences + 1
            if self._silences >= 3 or len(self._capture) >= 16:
                capture, self._capture = self._capture, []
                return _normaliser(np.concatenate(capture))
        elif sum(self._recents) >= 2:
            self._capture = list(self._avant)
            self._silences = 0
            self.pic = self.rapport
        return None


def _normaliser(audio):
    crete = float(np.abs(audio).max(initial=0))
    return (audio / crete * 0.5).astype(np.float32) if crete > 0 else audio.astype(np.float32)


# ------------------------------------------------------------------ mots d'arret

ARRET_RELANCE = ("stop", "attends", "attend", "attendez", "arrete", "arrete-toi", "arretez",
                 "tais-toi", "taisez-vous", "chut", "silence", "pause", "une seconde")
ARRET_FIN = ("laisse tomber", "c'est bon", "ok merci", "d'accord merci", "ferme-la", "la ferme")
_REMPLISSAGE = {"jarvis", "non", "euh", "heu", "eh", "oh", "ah", "hey", "he", "ok", "okay", "bon",
                "s'il", "te", "plait", "vous", "maintenant", "deja", "un", "peu", "toi", "stp", "merci"}


def ordre_arret(texte):
    """« relance » (Jarvis se tait et t'ecoute), « fin » (il se tait) ou None.

    Strict : la phrase doit etre COURTE et ne contenir QUE des mots d'arret (et quelques
    mots de remplissage : « Jarvis », « non », « euh », « s'il te plait »...). Ainsi un
    reste de la voix de Jarvis (« il y a un panneau stop ») ou « attendez que... » ne
    coupe rien."""
    from core.util import sans_accents
    plat = sans_accents(str(texte or "").lower().replace("’", "'").replace("‘", "'"))
    plat = " ".join("".join(c if c.isalnum() or c in "'-" else " " for c in plat).split())
    plat = plat.replace("tais toi", "tais-toi").replace("arrete toi", "arrete-toi").replace("ferme la", "ferme-la")
    if not plat or len(plat.split()) > 6:
        return None
    trouve, reste = None, f" {plat} "
    for genre, expressions in (("fin", ARRET_FIN), ("relance", ARRET_RELANCE)):
        for e in sorted(expressions, key=len, reverse=True):
            if f" {e} " in reste:
                trouve = trouve or genre
                reste = reste.replace(f" {e} ", " ")
    if not trouve or any(m.strip("'-") not in _REMPLISSAGE for m in reste.split()):
        return None
    return trouve


# Indice donne a Whisper : sur un mot isole, il hesite moins (« stop » et non « c'est tout »).
# Mais il pousse aussi a « entendre » ces mots dans un reste d'echo : on ne s'en sert que
# si la preuve acoustique est forte (residu tres au-dessus de l'habituel).
INVITE = "Stop. Attends. Tais-toi."
PIC_INVITE = 25.0


def _ecouter(whisper, extrait, invite):
    """Transcrit un residu capture. Renvoie (texte, probabilite de silence)."""
    audio = np.concatenate([np.zeros(4000, np.float32), extrait, np.zeros(4000, np.float32)])
    segments, _ = whisper.transcribe(audio, language="fr", beam_size=5, initial_prompt=invite,
                                     condition_on_previous_text=False, vad_filter=False)
    segments = list(segments)
    texte = " ".join(s.text for s in segments).strip()
    return texte, max((s.no_speech_prob for s in segments), default=1.0)


SILENCE_MAX = 0.35


def transcrire_arret(whisper, extrait, pic, pic_invite=PIC_INVITE):
    """Transcrit le residu capture et decide. Renvoie (ordre, texte) ; ordre None = on
    laisse Jarvis parler. 1) sans indice ; 2) avec indice si pic >= pic_invite."""
    texte, silence = _ecouter(whisper, extrait, None)
    ordre = ordre_arret(texte) if silence < SILENCE_MAX else None
    if ordre is None and pic >= pic_invite:
        texte, silence = _ecouter(whisper, extrait, INVITE)
        ordre = ordre_arret(texte) if silence < SILENCE_MAX else None
    return ordre, texte


# ------------------------------------------------------------ prise de parole
#
# Couper Jarvis par une vraie question (« attends, et pour les volcans ? ») et pas
# seulement par un mot d'arret. Le risque : un reste de SA propre voix, mal annule,
# transcrit comme une phrase -> il se couperait lui-meme. Trois preuves exigees :
#   1. preuve acoustique forte (residu tres au-dessus de l'echo habituel) ;
#   2. au moins deux vrais mots (hors remplissage) ;
#   3. ces mots ne viennent PAS de ce que Jarvis est en train de dire.
PIC_QUESTION = 12.0
_RECOUVREMENT_MAX = 0.5


def _mots(texte):
    from core.util import sans_accents
    plat = sans_accents(str(texte or "").lower())
    return ["".join(c for c in m if c.isalnum()) for m in plat.split()]


def est_prise_de_parole(texte, dit_par_jarvis=""):
    """Vrai si `texte` ressemble a une phrase de l'utilisateur, pas a un echo de Jarvis."""
    mots = [m for m in _mots(texte) if len(m) >= 3 and m not in _REMPLISSAGE]
    if len(mots) < 2:
        return False
    echo = set(_mots(dit_par_jarvis))
    commun = sum(1 for m in mots if m in echo)
    return commun / len(mots) < _RECOUVREMENT_MAX


def transcrire_interruption(whisper, extrait, pic, dit_par_jarvis="",
                            pic_invite=PIC_INVITE, pic_question=PIC_QUESTION):
    """Comme transcrire_arret, avec un troisieme cas. Renvoie (decision, texte) :
    « relance » / « fin » (mot d'arret), « question » (vraie prise de parole :
    Jarvis se tait et ecoute la suite) ou None (on laisse Jarvis parler)."""
    texte, silence = _ecouter(whisper, extrait, None)
    if silence < SILENCE_MAX:
        ordre = ordre_arret(texte)
        if ordre:
            return ordre, texte
        if pic >= pic_question and est_prise_de_parole(texte, dit_par_jarvis):
            return "question", texte
    if pic >= pic_invite:
        texte_indice, silence = _ecouter(whisper, extrait, INVITE)
        ordre = ordre_arret(texte_indice) if silence < SILENCE_MAX else None
        if ordre:
            return ordre, texte_indice
    return None, texte
