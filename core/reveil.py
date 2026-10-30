"""Mot d'activation : quel modele openWakeWord charger et quelle phrase afficher.

Par defaut, le modele « Hey Jarvis » fourni avec openWakeWord. Un modele
personnalise (ex. « Ok Jarvis », entraine avec le notebook openWakeWord) se
branche par config.yaml, sans toucher au code :

    assistant:
      modele_reveil: "modeles_reveil/ok_jarvis.onnx"    # relatif au projet ou absolu
      phrase_reveil: "Ok Jarvis"                        # ce qu'affichent HUD et console

Si le fichier configure est introuvable, on retombe sur « Hey Jarvis » en le
signalant : l'assistant doit toujours pouvoir etre reveille.
"""
import logging
from pathlib import Path

from core.config import reglage

LOG = logging.getLogger("jarvis.reveil")

_RACINE = Path(__file__).resolve().parent.parent
PHRASE_DEFAUT = "Hey Jarvis"


def modele_defaut():
    import openwakeword
    return Path(openwakeword.__file__).parent / "resources" / "models" / "hey_jarvis_v0.1.onnx"


def _modele_configure():
    brut = str(reglage("assistant.modele_reveil", "") or "").strip()
    if not brut:
        return None
    chemin = Path(brut)
    return chemin if chemin.is_absolute() else _RACINE / chemin


def modele_actif():
    """(chemin du modele, est_personnalise). Repli sur le modele par defaut."""
    chemin = _modele_configure()
    if chemin is not None:
        if chemin.is_file():
            return chemin, True
        LOG.warning("modele de reveil introuvable (%s) : repli sur « %s »",
                    chemin, PHRASE_DEFAUT)
    return modele_defaut(), False


def phrase():
    """Phrase a dire pour reveiller l'assistant, coherente avec le modele charge."""
    _, personnalise = modele_actif()
    if not personnalise:
        return PHRASE_DEFAUT
    return str(reglage("assistant.phrase_reveil", "") or "").strip() or PHRASE_DEFAUT


def charger():
    """Detecteur openWakeWord pret a l'emploi."""
    from openwakeword.model import Model
    chemin, _ = modele_actif()
    return Model(wakeword_model_paths=[str(chemin)])
