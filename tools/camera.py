"""Regarder par la webcam, a la demande (core/camera.py).

N1 : l'utilisateur le demande lui-meme et la photo n'est jamais enregistree. Mais une
camera est sensible : jamais exposee au MCP, refusee depuis un satellite (on ne
photographie pas le bureau depuis la cuisine), et soumise a confirmation apres la
lecture d'un contenu externe (une page ne peut pas allumer la camera).
"""
import logging

from core import camera
from core.registre import outil

LOG = logging.getLogger("jarvis.camera")


@outil(
    nom="regarder_camera",
    description="Prend une photo avec la webcam et l'analyse pour repondre. Pour 'regarde ce "
                "que je tiens', 'c'est quoi ce composant', 'lis cette etiquette', 'tu vois "
                "ma carte electronique ?', 'cette piece est-elle cassee ?'. La photo n'est "
                "pas enregistree. Pour l'ECRAN du PC, utilise plutot capture_screen.",
    parametres={
        "type": "object",
        "properties": {
            "question": {"type": "string",
                         "description": "Ce que l'utilisateur veut savoir sur ce qu'il montre."},
        },
        "required": ["question"],
    },
    lent=True,
    phrase_attente="Je regarde. Montre-le bien devant la caméra.",
)
def regarder_camera(question: str) -> str:
    try:
        image, (largeur, hauteur) = camera.photographier()
    except camera.ErreurCamera as e:
        return str(e)
    try:
        return camera.analyser(question or "Qu'est-ce que tu vois ?", image)
    except Exception:
        LOG.exception("camera : analyse impossible")
        return "J'ai pris la photo, mais je n'arrive pas a l'analyser pour le moment."
