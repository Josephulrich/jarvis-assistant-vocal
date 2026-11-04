"""Configuration commune des tests : les journaux des tests ne vont JAMAIS dans
logs/jarvis.log (le vrai journal de l'utilisateur, qu'on lit pour diagnostiquer), et
les tests ne lisent ni n'ecrivent JAMAIS config.yaml (ses reglages changeraient leurs
resultats, et config.definir le reecrirait) : ils partent de config.example.yaml."""
import logging
import shutil
import tempfile
from pathlib import Path

from core import config, journal

_CONFIG_TESTS = Path(tempfile.mkdtemp(prefix="jarvis-tests-config-")) / "config.yaml"
shutil.copy(Path(config.FICHIER).with_name("config.example.yaml"), _CONFIG_TESTS)
config.FICHIER = _CONFIG_TESTS
config._CONFIG = None
config.definir("kicad.ouvrir", False)           # jamais de fenetre KiCad pendant les tests

journal.DOSSIER = Path(tempfile.mkdtemp(prefix="jarvis-tests-logs-"))
if journal._LOG is not None:                    # deja configure : on le redirige aussi
    for handler in list(journal._LOG.handlers):
        journal._LOG.removeHandler(handler)
        handler.close()
    journal._LOG = None
journal.obtenir()
logging.getLogger("jarvis").info("tests : journal temporaire")
