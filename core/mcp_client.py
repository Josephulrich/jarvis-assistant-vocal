"""Jarvis client MCP : brancher des logiciels externes (KiCad, FreeCAD...) comme des mains.

Un serveur MCP est un programme local lance en sous-processus (transport stdio) qui
expose des outils. Jarvis le demarre a la demande, garde la session ouverte dans un fil
dedie (le SDK MCP est asynchrone, Jarvis ne l'est pas) et appelle ses outils de facon
synchrone.

Configuration (config.yaml), un bloc par serveur :

    mcp_clients:
      kicad:
        commande: "outils_externes/mcp-kicad/mcp-kicad.exe"
        args: []
        dossier: "outils_externes/mcp-kicad"

Securite : seuls les serveurs declares dans la config sont lances ; l'environnement
transmis est reduit (pas de cles de Jarvis) ; les outils MCP ne sont jamais exposes au
modele conversationnel general, seulement a l'agent ingenieur qui en a besoin.
"""
import asyncio
import logging
import os
import threading
from pathlib import Path

from core.config import reglage

LOG = logging.getLogger("jarvis.mcp_client")
RACINE = Path(__file__).resolve().parent.parent
# Variables utiles a un logiciel local ; jamais les cles API de Jarvis.
_ENV_TRANSMIS = ("SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PATH", "USERPROFILE", "HOMEDRIVE",
                 "HOMEPATH", "LOCALAPPDATA", "APPDATA", "PROGRAMFILES", "PROGRAMDATA",
                 "COMPUTERNAME", "PATHEXT", "COMSPEC")


class ErreurMCP(RuntimeError):
    """Serveur MCP absent, injoignable, ou outil en echec (message lisible)."""


class ServeurMCP:
    def __init__(self, nom, commande, args=(), dossier=None, env=None, delai=180):
        self.nom, self.commande, self.args = nom, str(commande), [str(a) for a in args]
        self.dossier = str(dossier) if dossier else None
        self.env = env
        self.delai = delai
        self._boucle = None
        self._session = None
        self._outils = []
        self._pret = threading.Event()
        self._arret = None
        self._erreur = None
        self._fil = None

    # -- cycle de vie --
    def demarrer(self, attente=60):
        if self._session is not None:
            return self
        chemin = Path(self.commande)
        if chemin.parent != Path(".") and not chemin.exists():   # un nom nu se cherche dans PATH
            raise ErreurMCP(f"Le serveur MCP « {self.nom} » est introuvable ({self.commande}).")
        self._pret.clear()
        self._erreur = None
        self._fil = threading.Thread(target=self._executer, name=f"mcp-{self.nom}", daemon=True)
        self._fil.start()
        if not self._pret.wait(attente):
            raise ErreurMCP(f"Le serveur MCP « {self.nom} » ne repond pas au demarrage.")
        if self._erreur:
            raise ErreurMCP(f"Le serveur MCP « {self.nom} » n'a pas demarre : {self._erreur}")
        return self

    def _executer(self):
        asyncio.run(self._session_ouverte())

    async def _session_ouverte(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        self._boucle = asyncio.get_running_loop()
        self._arret = asyncio.Event()
        env = self.env if self.env is not None else {
            k: v for k, v in os.environ.items() if k.upper() in _ENV_TRANSMIS}
        parametres = StdioServerParameters(command=self.commande, args=self.args,
                                           cwd=self.dossier, env=env)
        try:
            async with stdio_client(parametres) as (lecture, ecriture):
                async with ClientSession(lecture, ecriture) as session:
                    await session.initialize()
                    self._outils = (await session.list_tools()).tools
                    self._session = session
                    LOG.info("mcp: %s demarre (%d outils)", self.nom, len(self._outils))
                    self._pret.set()
                    await self._arret.wait()
        except BaseException as e:                     # noqa: BLE001 (on rapporte tout)
            self._erreur = f"{type(e).__name__}: {e}"[:300]
            LOG.warning("mcp: %s arrete (%s)", self.nom, self._erreur)
        finally:
            self._session = None
            self._pret.set()

    def arreter(self):
        if self._boucle and self._arret:
            self._boucle.call_soon_threadsafe(self._arret.set)
        if self._fil:
            self._fil.join(timeout=10)

    # -- outils --
    def outils(self, noms=None):
        """Schemas des outils au format Ollama/OpenAI (function calling)."""
        self.demarrer()
        return [{"type": "function", "function": {
            "name": o.name, "description": (o.description or "")[:1500],
            "parameters": _attr(o, "input_schema", "inputSchema") or {"type": "object", "properties": {}}}}
            for o in self._outils if noms is None or o.name in noms]

    def appeler(self, nom, arguments=None, delai=None):
        """Appelle un outil et renvoie son texte. Leve ErreurMCP si l'outil echoue."""
        self.demarrer()
        if self._session is None:
            raise ErreurMCP(f"Le serveur MCP « {self.nom} » s'est arrete.")
        futur = asyncio.run_coroutine_threadsafe(
            self._session.call_tool(nom, arguments or {}), self._boucle)
        try:
            resultat = futur.result(timeout=delai or self.delai)
        except TimeoutError:
            futur.cancel()
            raise ErreurMCP(f"L'outil {nom} n'a pas repondu en {delai or self.delai} s.") from None
        texte = "\n".join(getattr(c, "text", "") for c in (resultat.content or [])
                          if getattr(c, "type", "") == "text").strip()
        if _attr(resultat, "is_error", "isError"):
            raise ErreurMCP(texte[:2000] or f"L'outil {nom} a echoue.")
        return texte


def _attr(objet, *noms):
    """Champ du SDK MCP sous son nom v2 (snake_case) ou v1 (camelCase)."""
    for nom in noms:
        valeur = getattr(objet, nom, None)
        if valeur is not None:
            return valeur
    return None


_SERVEURS = {}
_VERROU = threading.Lock()
# Emplacements par defaut (outils_externes/, hors depot) quand config.yaml ne dit rien.
_DEFAUTS = {
    "kicad": {"commande": "outils_externes/mcp-kicad/mcp-kicad.exe", "dossier": "outils_externes/mcp-kicad"},
}


def _conf(nom):
    conf = reglage(f"mcp_clients.{nom}", None)
    return conf if isinstance(conf, dict) and conf.get("commande") else _DEFAUTS.get(nom)


def configure(nom):
    """Le serveur `nom` est declare (ou installe a son emplacement par defaut)."""
    conf = _conf(nom)
    if not isinstance(conf, dict) or not conf.get("commande"):
        return False
    return _chemin(conf["commande"]).exists()


def _chemin(valeur):
    p = Path(os.path.expandvars(str(valeur)))
    return p if p.is_absolute() else RACINE / p


def serveur(nom):
    """Serveur MCP `nom` (demarre a la premiere utilisation, puis garde ouvert)."""
    with _VERROU:
        if nom in _SERVEURS:
            return _SERVEURS[nom]
        conf = _conf(nom)
        if not conf:
            raise ErreurMCP(f"Aucun serveur MCP « {nom} » dans config.yaml (mcp_clients.{nom}).")
        commande = _chemin(conf["commande"])
        if not commande.exists():
            raise ErreurMCP(f"Le programme du serveur MCP « {nom} » est introuvable : {commande}.")
        dossier = _chemin(conf["dossier"]) if conf.get("dossier") else commande.parent
        _SERVEURS[nom] = ServeurMCP(nom, commande, conf.get("args") or [], dossier,
                                    delai=int(conf.get("delai", 180)))
        return _SERVEURS[nom]


def arreter_tout():
    with _VERROU:
        for s in _SERVEURS.values():
            s.arreter()
        _SERVEURS.clear()
