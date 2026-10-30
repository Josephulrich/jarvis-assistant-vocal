"""Webcam : une photo a la demande, analysee, jamais enregistree.

« Jarvis, c'est quoi ce composant que je tiens ? » : la webcam s'allume le temps
d'une photo, puis se libere. L'image reste en memoire (jamais ecrite sur disque) et
part au modele de vision : local (Ollama) en mode local, cloud sinon.

Une webcam ne s'ouvre que dans une application a la fois : si le controle par gestes
la tient, on le dit clairement au lieu d'echouer en silence.
"""
import base64
import logging
import sys
import time

from core.config import reglage

LOG = logging.getLogger("jarvis.camera")

LARGEUR_MAX = 1280
IMAGES_DE_CHAUFFE = 8        # l'exposition automatique se regle sur les premieres images


class ErreurCamera(RuntimeError):
    """Photo impossible (message lisible pour l'utilisateur)."""


def _gestes_actifs():
    try:
        from core import gestes
        return bool(gestes.statut().get("actif"))
    except Exception:
        return False


def photographier(device=None):
    """Prend une photo. Renvoie (jpeg en base64, (largeur, hauteur)).
    Leve ErreurCamera avec une explication sinon."""
    try:
        import cv2
    except ImportError:
        raise ErreurCamera("La camera n'est pas disponible sur cette machine "
                           "(OpenCV absent, par exemple sur Windows ARM64).") from None
    index = int(device if device is not None else reglage("camera.device",
                                                         reglage("gestes.device", 0)) or 0)
    debut = time.monotonic()
    backend = cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY
    cap = cv2.VideoCapture(index, backend)
    try:
        if not cap.isOpened():
            if _gestes_actifs():
                raise ErreurCamera("La webcam est deja utilisee par le controle par gestes. "
                                   "Coupe les gestes, puis redemande-moi.")
            raise ErreurCamera("Je n'arrive pas a ouvrir la webcam (debranchee, ou utilisee "
                               "par une autre application comme une visio).")
        image = None
        for _ in range(IMAGES_DE_CHAUFFE):
            ok, lue = cap.read()
            if ok:
                image = lue
        if image is None:
            raise ErreurCamera("La webcam ne renvoie aucune image.")
    finally:
        cap.release()                       # la webcam s'eteint aussitot
    hauteur, largeur = image.shape[:2]
    if largeur > LARGEUR_MAX:
        ratio = LARGEUR_MAX / largeur
        image = cv2.resize(image, (LARGEUR_MAX, max(1, round(hauteur * ratio))))
        hauteur, largeur = image.shape[:2]
    ok, jpeg = cv2.imencode(".jpg", image, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
    if not ok:
        raise ErreurCamera("Impossible d'encoder la photo.")
    LOG.info("camera : photo %dx%d en %.1fs (non enregistree)", largeur, hauteur,
             time.monotonic() - debut)
    return base64.b64encode(jpeg.tobytes()).decode("ascii"), (largeur, hauteur)


SYSTEME_VISION = (
    "Tu es Jarvis. Tu regardes une photo prise a l'instant par la webcam de l'utilisateur, "
    "a sa demande. Reponds en francais, brievement et precisement, a sa question. Pour un "
    "objet technique (composant, outil, piece), donne son nom, ses reperes visibles "
    "(marquages, couleurs, broches) et ce que tu en deduis, en signalant ton degre de "
    "certitude. Ne decris pas la personne ni la piece sauf si on te le demande."
)


def analyser(question, image_b64):
    """Analyse la photo : modele local en mode local, cloud sinon."""
    from core.routage import mode_actuel
    if mode_actuel() == "local":
        from core.llm import analyser_vision
        return analyser_vision(question, image_b64, SYSTEME_VISION)
    from core import cloud
    if not cloud.disponible():
        return "Aucun fournisseur cloud avec vision n'est configure."
    return cloud.repondre_vision(SYSTEME_VISION, question, image_b64, qualite=False)
