"""Configuration commune des tests : les journaux des tests ne vont JAMAIS dans
logs/jarvis.log (le vrai journal de l'utilisateur, qu'on lit pour diagnostiquer)."""
import logging
import tempfile
from pathlib import Path

from core import journal

journal.DOSSIER = Path(tempfile.mkdtemp(prefix="jarvis-tests-logs-"))
if journal._LOG is not None:                    # deja configure : on le redirige aussi
    for handler in list(journal._LOG.handlers):
        journal._LOG.removeHandler(handler)
        handler.close()
    journal._LOG = None
journal.obtenir()
logging.getLogger("jarvis").info("tests : journal temporaire")
