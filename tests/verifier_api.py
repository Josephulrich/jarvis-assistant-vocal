"""Appelle chaque service en vrai et dit lequel fonctionne (reseau requis, hors pytest).

    uv run python tests/verifier_api.py            connexion directe
    uv run python tests/verifier_api.py --tor      a travers Tor
"""
import concurrent.futures as cf
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8")
from core import api_connecteur
from core.api_catalogue import SERVICES
from core.api_erreurs import ReponseDirecte

PAR_TOR = "--tor" in sys.argv


def essayer(ident):
    service = SERVICES[ident]
    texte = api_connecteur.interroger(ident, service["ex"], anonyme=PAR_TOR)
    return ident, not isinstance(texte, ReponseDirecte), str(texte)


with cf.ThreadPoolExecutor(6 if PAR_TOR else 12) as groupe:
    resultats = list(groupe.map(essayer, SERVICES))
bons = [r for r in resultats if r[1]]
print(f"{len(bons)} sur {len(resultats)} services fonctionnent" + (" a travers Tor" if PAR_TOR else ""))
for ident, ok, texte in resultats:
    print(("OK " if ok else "KO "), ident, "|", " ".join(texte.split())[:130 if ok else 150])
sortie = Path("donnees") / ("api_verifiees_tor.json" if PAR_TOR else "api_verifiees.json")
sortie.write_text(json.dumps({i: o for i, o, _ in resultats}, indent=0), encoding="utf-8")
