"""Abstraction du modele de langage : le reste du code ignore quel provider tourne.

Trois implementations, choisies par config.yaml :
  - OpenAIProvider : Responses API (cloud recommande, GPT-6 Astra disponible).
  - ClaudeProvider : API Anthropic (repli compatible pour les anciennes configs).
  - OllamaProvider : Ollama en local (http://127.0.0.1:11434), 100% offline.

Les deux exposent la meme methode `repondre(systeme, historique, outils)` et
renvoient un objet a la forme d'une reponse Anthropic (.stop_reason + .content,
chaque bloc ayant .type / .text / .name / .input / .id). Ainsi la boucle de
dialogue de jarvis ne change pas selon le provider.

L'historique reste au format "content blocks" d'Anthropic ; OllamaProvider le
traduit vers/depuis le format d'Ollama de facon interne.
"""
import json
import logging
import threading
import time

# Magasin de certificats Windows (Malwarebytes intercepte le TLS : sans ca, les
# appels a l'API Anthropic echouent en "certificate verify failed").
try:
    import truststore
    truststore.inject_into_ssl()
except Exception:
    pass

from core import tri_cloud
from core.config import OLLAMA_DEFAUT, adresse_locale, reglage
from core import cloud

LOG = logging.getLogger("jarvis")
DELAI_REPONSE = 300             # le modele local peut ecrire un long script sur 8 Go de VRAM


class Bloc:
    """Imite un bloc de contenu Anthropic (text ou tool_use)."""

    def __init__(self, type, text=None, id=None, name=None, input=None):
        self.type = type
        self.text = text
        self.id = id
        self.name = name
        self.input = input


class Reponse:
    def __init__(self, stop_reason, content):
        self.stop_reason = stop_reason
        self.content = content


# --------------------------------------------------------------- interface

class ProviderLLM:
    nom = "?"

    def disponible(self):
        return True

    def repondre(self, systeme, historique, outils):
        raise NotImplementedError

    def prechauffer(self, systeme=""):
        """Prepare le modele avant la premiere question (rien a faire en cloud)."""

    def repondre_flux(self, systeme, historique, outils, sur_texte):
        """Comme repondre(), en passant le texte a sur_texte(fragment) au fil de
        l'eau. Repli par defaut : reponse complete, puis son texte d'un bloc."""
        rep = self.repondre(systeme, historique, outils)
        for bloc in getattr(rep, "content", None) or []:
            if getattr(bloc, "type", None) == "text" and bloc.text:
                sur_texte(bloc.text)
        return rep


# --------------------------------------------------------------- OpenAI (cloud)

class OpenAIProvider(ProviderLLM):
    """Adaptateur Responses API -> forme historique comprise par jarvis."""

    nom = "OpenAI"

    def __init__(self, modele=None, qualite=False):
        self.modele = modele or cloud.modele(qualite=qualite)
        self.qualite = qualite
        self.client = cloud.client_openai()

    def disponible(self):
        return self.client is not None

    @staticmethod
    def _outils(outils):
        return [{
            "type": "function",
            "name": o["name"],
            "description": o.get("description", ""),
            "parameters": o.get("input_schema", {
                "type": "object", "properties": {}}),
            "strict": False,
        } for o in outils]

    @staticmethod
    def _contenu_image(contenu):
        for item in contenu or []:
            if not isinstance(item, dict) or item.get("type") != "image":
                continue
            src = item.get("source", {}) or {}
            if src.get("type") == "base64" and src.get("data"):
                mime = src.get("media_type", "image/jpeg")
                return f"data:{mime};base64,{src['data']}"
        return ""

    def _traduire(self, historique):
        """Historique Anthropic interne -> items Responses API."""
        items = []
        for message in historique:
            role = message.get("role", "user")
            contenu = message.get("content", "")
            if isinstance(contenu, str):
                items.append({"role": role, "content": contenu})
                continue

            if role == "assistant":
                textes = [b.text for b in (contenu or [])
                          if getattr(b, "type", None) == "text" and b.text]
                if textes:
                    items.append({"role": "assistant", "content": " ".join(textes)})
                for bloc in contenu or []:
                    if getattr(bloc, "type", None) != "tool_use":
                        continue
                    items.append({
                        "type": "function_call",
                        "call_id": bloc.id,
                        "name": bloc.name,
                        "arguments": json.dumps(bloc.input or {}, ensure_ascii=False),
                    })
                continue

            # Les resultats d'outils sont des items autonomes. Une capture est
            # ajoutee comme image utilisateur juste apres son function output.
            for resultat in contenu or []:
                if not isinstance(resultat, dict) or resultat.get("type") != "tool_result":
                    continue
                sortie = resultat.get("content", "")
                image = self._contenu_image(sortie) if isinstance(sortie, list) else ""
                items.append({
                    "type": "function_call_output",
                    "call_id": resultat.get("tool_use_id", ""),
                    "output": "Capture d'ecran disponible." if image else str(sortie),
                })
                if image:
                    items.append({"role": "user", "content": [{
                        "type": "input_image", "image_url": image,
                    }]})
        return items

    def _requete(self, systeme, historique, outils):
        kwargs = {
            "model": self.modele,
            "instructions": systeme,
            "input": self._traduire(historique),
            "max_output_tokens": int(reglage("openai.max_output_tokens", 2048)),
            "store": False,
        }
        outils_api = self._outils(outils)
        if outils_api:
            kwargs["tools"] = outils_api
            kwargs["parallel_tool_calls"] = True
        raisonnement = cloud._raisonnement(self.modele, self.qualite)
        if raisonnement:
            kwargs["reasoning"] = raisonnement
        return kwargs

    def repondre(self, systeme, historique, outils):
        rep = self.client.responses.create(**self._requete(systeme, historique, outils))
        cloud.enregistrer_usage(rep, "OpenAI (Jarvis)", self.modele)
        return self._convertir(rep)

    def repondre_flux(self, systeme, historique, outils, sur_texte):
        final = None
        evenements = self.client.responses.create(
            stream=True, **self._requete(systeme, historique, outils))
        for ev in evenements:
            genre = getattr(ev, "type", "")
            if genre == "response.output_text.delta":
                sur_texte(getattr(ev, "delta", "") or "")
            elif genre == "response.completed":
                final = getattr(ev, "response", None)
            elif genre in ("response.failed", "error"):
                raise RuntimeError(f"OpenAI stream : {genre}")
        if final is None:
            raise RuntimeError("OpenAI stream termine sans reponse finale")
        cloud.enregistrer_usage(final, "OpenAI (Jarvis)", self.modele)
        return self._convertir(final)

    @staticmethod
    def _convertir(rep):
        """Reponse Responses API -> Reponse a la forme Anthropic."""
        blocs = []
        texte = (getattr(rep, "output_text", "") or "").strip()
        if texte:
            blocs.append(Bloc("text", text=texte))
        for item in getattr(rep, "output", []) or []:
            if getattr(item, "type", None) != "function_call":
                continue
            brut = getattr(item, "arguments", "{}") or "{}"
            try:
                arguments = json.loads(brut) if isinstance(brut, str) else dict(brut)
            except (ValueError, TypeError):
                LOG.warning("OpenAI: arguments outil invalides (%s)", brut)
                arguments = {}
            blocs.append(Bloc(
                "tool_use",
                id=getattr(item, "call_id", None) or getattr(item, "id", None),
                name=getattr(item, "name", ""),
                input=arguments,
            ))
        stop = "tool_use" if any(b.type == "tool_use" for b in blocs) else "end"
        return Reponse(stop, blocs)


# --------------------------------------------------------------- Claude (cloud)

class ClaudeProvider(ProviderLLM):
    nom = "Claude"

    def __init__(self, modele=None):
        import anthropic
        cle = reglage("anthropic.cle", "")
        self.modele = modele or reglage("anthropic.modele", "claude-haiku-4-5")
        self.client = anthropic.Anthropic(api_key=cle) if cle else None

    def disponible(self):
        return self.client is not None

    def _requete(self, systeme, historique, outils):
        kwargs = {
            "model": self.modele,
            "max_tokens": 1024,
            "system": [{"type": "text", "text": systeme,
                        "cache_control": {"type": "ephemeral"}}],
            "messages": historique,
        }
        if outils:
            kwargs["tools"] = outils
        return kwargs

    def repondre(self, systeme, historique, outils):
        # La reponse native Anthropic a deja la bonne forme (.stop_reason/.content).
        rep = self.client.messages.create(**self._requete(systeme, historique, outils))
        return self._comptabiliser(rep)

    def repondre_flux(self, systeme, historique, outils, sur_texte):
        with self.client.messages.stream(**self._requete(systeme, historique, outils)) as flux:
            for fragment in flux.text_stream:
                sur_texte(fragment)
            rep = flux.get_final_message()
        return self._comptabiliser(rep)

    def _comptabiliser(self, rep):
        # Comptabilite (N9) : tokens + cout estime, par jour, cote Jarvis.
        try:
            u = getattr(rep, "usage", None)
            if u is not None:
                from core import budget
                budget.enregistrer(
                    "Claude (Jarvis)", self.modele,
                    getattr(u, "input_tokens", 0) or 0,
                    getattr(u, "output_tokens", 0) or 0,
                    cache_read=getattr(u, "cache_read_input_tokens", 0) or 0,
                    cache_creation=getattr(u, "cache_creation_input_tokens", 0) or 0)
        except Exception:
            pass
        return rep



# --------------------------------------------------------------- FreeLLMPool (cloud)

class FreeLLMPoolProvider(ProviderLLM):
    """Adaptateur cloud FreeLLMPool / multi-fournisseurs."""
    nom = "FreeLLMPool"

    def __init__(self, modele=None):
        self.modele = modele or reglage("freellmpool.modele", "gpt-4o-mini")
        self.url = reglage("freellmpool.url", "https://api.openai.com/v1")
        self.cle = reglage("freellmpool.cle", reglage("openai.cle", ""))

    def disponible(self):
        return bool(self.cle)

    def _openai(self):
        from openai import OpenAI
        p = OpenAIProvider(modele=self.modele)
        p.client = OpenAI(base_url=self.url, api_key=self.cle or "dummy")
        return p

    def repondre(self, systeme, historique, outils):
        return self._openai().repondre(systeme, historique, outils)

    def repondre_flux(self, systeme, historique, outils, sur_texte):
        return self._openai().repondre_flux(systeme, historique, outils, sur_texte)


def fournisseur_cloud():
    """Sélectionne le provider cloud actif (freellmpool, openai ou claude)."""
    fourn = str(reglage("cloud.fournisseur", "") or "").strip().lower()
    if fourn == "freellmpool" or reglage("freellmpool.actif", False):
        LOG.info("Routeur: appel du provider cloud FreeLLMPool")
        return FreeLLMPoolProvider()
    elif fourn == "claude" or (fourn == "anthropic" and not reglage("openai.cle", "")):
        LOG.info("Routeur: appel du provider cloud Claude")
        return ClaudeProvider(cloud.modele(qualite=False))
    else:
        LOG.info("Routeur: appel du provider cloud OpenAI / FreeLLMPool")
        return OpenAIProvider(cloud.modele(qualite=False), qualite=False)


def analyser_vision(question: str, image_b64: str, systeme: str = "") -> str:
    """Analyse une image d'écran avec un modèle de vision.

    1. Tente un modèle local avec vision si configuré (ollama.modele_vision).
    2. Sinon, demande confirmation cloud si requis et bascule vers freellmpool / cloud.
    """
    sys_prompt = systeme or (
        "Tu es JARVIS. Tu aides l'utilisateur en observant une capture de son écran. "
        "Réponds en français, avec concision, clarté et précision. Décris uniquement "
        "ce qui répond directement à sa question."
    )

    # 1. Tentative locale si un modèle de vision Ollama est configuré
    # Sans modele de vision dedie, le modele local principal (qwen3.5 voit les images) ;
    # s'il ne sait pas, Ollama refuse et on passe a l'etape suivante.
    from core.routage import mode_actuel
    modele_vision_local = (reglage("ollama.modele_vision", "")
                           or (reglage("ollama.modele", "") if mode_actuel() == "local" else ""))
    if modele_vision_local:
        hote = adresse_locale(reglage("ollama.hote", OLLAMA_DEFAUT))
        try:
            import requests
            corps = {
                "model": modele_vision_local,
                "messages": [
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": question, "images": [image_b64]}
                ],
                "stream": False,
                # Sans think=false, qwen3.5 « reflechit » longuement : plus d'une minute
                # au lieu de ~3 s pour decrire une image.
                "think": reflexion_ollama(modele_vision_local),
                "keep_alive": str(reglage("ollama.garder_charge", "30m") or "30m"),
                "options": {"temperature": 0.2, "num_ctx": contexte_ollama(),
                            **({} if est_cloud(modele_vision_local) else couches_gpu())}
            }
            r = requests.post(f"{hote}/api/chat", json=corps, timeout=60)
            if r.status_code == 200:
                texte = r.json().get("message", {}).get("content", "").strip()
                if texte:
                    return texte
        except Exception as e:
            LOG.warning("Échec vision locale (%s) : %s", modele_vision_local, e)

    # 2. Modèle local sans vision -> demande de confirmation cloud
    if not demander_confirmation_cloud("analyse d'une image"):
        return ("Je reste en local, et mon modèle local n'a pas pu analyser l'image : "
                "rien n'a été envoyé au cloud.")

    # 3. Basculement vers FreeLLMPool / OpenAI
    cle = reglage("freellmpool.cle", reglage("openai.cle", ""))
    url = reglage("freellmpool.url", "https://api.openai.com/v1")
    modele = reglage("freellmpool.modele_vision", reglage("freellmpool.modele", "gpt-4o-mini"))

    if cle:
        try:
            from openai import OpenAI
            client = OpenAI(base_url=url, api_key=cle)
            rep = client.chat.completions.create(
                model=modele,
                messages=[
                    {"role": "system", "content": sys_prompt},
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": question},
                            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}}
                        ]
                    }
                ],
                max_tokens=800,
                temperature=0.3
            )
            return (rep.choices[0].message.content or "").strip()
        except Exception as e:
            LOG.exception("Échec analyse vision via FreeLLMPool/OpenAI : %s", e)

    # 4. Repli sur cloud (Claude si présent)
    try:
        from core import cloud
        if cloud.disponible():
            return cloud.repondre_vision(sys_prompt, question, image_b64)
    except Exception as e:
        LOG.exception("Échec repli cloud vision : %s", e)

    return "Impossible d'analyser l'image : aucun fournisseur cloud avec vision n'est disponible."


# --------------------------------------------------------------- Confirmation Cloud

_CLOUD_AUTORISE_SESSION = False
_EVENT_CONFIRMATION_CLOUD = threading.Event()
_REPONSE_CONFIRMATION_CLOUD = None
_VERROU_CONFIRMATION_CLOUD = threading.Lock()
_ATTENTE_CONFIRMATION_CLOUD = False
_RAISON_CONFIRMATION_CLOUD = ""


def attente_confirmation_cloud() -> bool:
    """Indique si une confirmation de basculement vers le cloud est actuellement en attente."""
    return _ATTENTE_CONFIRMATION_CLOUD


def raison_confirmation_cloud() -> str:
    """Raison de la demande de basculement cloud en cours."""
    return _RAISON_CONFIRMATION_CLOUD


def resoudre_confirmation_cloud(reponse: str | bool) -> bool:
    """Résout une demande de confirmation de basculement cloud ('oui', 'non', 'toujours', etc.)."""
    global _REPONSE_CONFIRMATION_CLOUD, _CLOUD_AUTORISE_SESSION
    from core.confirmation_vocale import OUI, TOUJOURS, interpreter_confirmation

    decision = False
    memoriser = False
    if isinstance(reponse, bool):
        decision = reponse
    else:
        interp = interpreter_confirmation(str(reponse))
        if interp == TOUJOURS:
            decision = True
            memoriser = True
        elif interp == OUI:
            decision = True
        else:
            decision = False

    with _VERROU_CONFIRMATION_CLOUD:
        if memoriser and reglage("routage.memoire_session", True):
            _CLOUD_AUTORISE_SESSION = True
            LOG.info("Confirmation cloud : mémorisé pour toute la session.")
        _REPONSE_CONFIRMATION_CLOUD = decision
        _EVENT_CONFIRMATION_CLOUD.set()

    return decision


def reinitialiser_session_cloud():
    """Réinitialise la mémoire de session du basculement cloud."""
    global _CLOUD_AUTORISE_SESSION
    _CLOUD_AUTORISE_SESSION = False


def demander_confirmation_cloud(raison: str = "") -> bool:
    """Demande l'accord de l'utilisateur (vocal et visuel HUD) avant d'envoyer des données au cloud.

    Garantit la confidentialité en local : aucun appel cloud n'est exécuté sans accord explicite.
    Retourne True si accepté, False si refusé ou expiré au bout de 30 secondes (défaut local).
    """
    global _ATTENTE_CONFIRMATION_CLOUD, _RAISON_CONFIRMATION_CLOUD, _REPONSE_CONFIRMATION_CLOUD

    # 0. Sans cle cloud, inutile de demander : la reponse serait un echec.
    if not cloud.disponible():
        LOG.info("Basculement cloud impossible (%s) : aucune cle configuree, maintien en local.", raison)
        return False

    # 1. Vérifie si la confirmation est activée dans la config
    if not reglage("routage.demander_confirmation_cloud", True):
        LOG.info("Confirmation cloud désactivée par configuration : basculement direct autorisé.")
        return True

    # 2. Vérifie la mémoire de session
    if reglage("routage.memoire_session", True) and _CLOUD_AUTORISE_SESSION:
        LOG.info("Confirmation cloud accordée via mémoire de session (%s).", raison)
        return True

    with _VERROU_CONFIRMATION_CLOUD:
        _ATTENTE_CONFIRMATION_CLOUD = True
        _RAISON_CONFIRMATION_CLOUD = raison
        _REPONSE_CONFIRMATION_CLOUD = None
        _EVENT_CONFIRMATION_CLOUD.clear()

    # 3. Notification visuelle au HUD
    try:
        import hud
        hud.confirmation_cloud(True, raison=raison)
    except Exception:
        pass

    # 4. Annonce vocale
    question_vocale = "J'ai besoin de plus de puissance pour cette tâche. Puis-je utiliser le cloud ?"
    try:
        from core import voix
        voix.parler(question_vocale)
    except Exception:
        try:
            from core import tts
            module_tts = tts.tts()
            if module_tts:
                res = module_tts.synthetiser(tts.prononcer(question_vocale))
                if res:
                    import sounddevice as sd
                    audio, freq = res
                    sd.play(audio, freq)
                    sd.wait()
        except Exception:
            LOG.info("(Demande vocale non émise) %s", question_vocale)

    # 5. Attente de la réponse de l'utilisateur (30s max)
    LOG.info("En attente de confirmation utilisateur pour le basculement cloud (%s, 30s max)...", raison)
    signale = _EVENT_CONFIRMATION_CLOUD.wait(timeout=30.0)

    with _VERROU_CONFIRMATION_CLOUD:
        _ATTENTE_CONFIRMATION_CLOUD = False
        decision_recue = _REPONSE_CONFIRMATION_CLOUD

    # 6. Masquage du bandeau sur le HUD
    try:
        import hud
        hud.confirmation_cloud(False)
    except Exception:
        pass

    if not signale or decision_recue is not True:
        LOG.info("Basculement cloud refusé ou délai expiré (réponse=%s, timeout=%s). Maintien en local.",
                 decision_recue, not signale)
        return False

    LOG.info("Basculement cloud accepté par l'utilisateur (raison: %s).", raison)
    return True

# --------------------------------------------------------------- Ollama (local)

def est_cloud(modele):
    """Vrai pour un modele Ollama Cloud (« gpt-oss:120b-cloud », « gemma4:cloud »)."""
    return str(modele or "").endswith("cloud")


def reflexion_ollama(modele=""):
    """Valeur de « think » pour Ollama. gpt-oss ignore false et raisonne longuement (5 s
    avant le premier mot, reponses vides) : il lui faut un niveau, « low » (1,6 s)."""
    valeur = reglage("ollama.think_cloud" if est_cloud(modele) else "ollama.think",
                     "low" if est_cloud(modele) else False)
    return valeur if isinstance(valeur, str) and valeur else bool(valeur)


def couches_gpu():
    """Couches du modele sur la carte (ollama.num_gpu), pour laisser la place a Whisper.
    Ollama ne compte pas la memoire de travail de Whisper : sur 8 Go, granite4.2:8b et
    Whisper medium se marchaient dessus (23 s par reponse, 4 s en limitant a 34 couches).
    Meme valeur partout : une autre forcerait Ollama a recharger le modele."""
    valeur = reglage("ollama.num_gpu", None)
    return {} if valeur in (None, "") else {"num_gpu": int(valeur)}


def contexte_ollama():
    """Fenetre de contexte du modele local (jetons). Sans elle, Ollama s'arrete a 2 048 et
    TRONQUE en silence le debut du prompt : la consigne et les outils (4 000 a 18 000
    jetons). Meme valeur pour tous les appels du modele principal (une valeur differente
    forcerait Ollama a recharger le modele)."""
    return max(4096, min(int(reglage("ollama.contexte", 24576) or 24576), 131072))


class OllamaProvider(ProviderLLM):
    nom = "Ollama"
    secours = None                       # modele local de repli quand le cerveau est cloud
    _cloud_en_pause_jusqu = 0.0
    _appel = threading.local()         # choix du modele, propre a chaque appel

    def __init__(self):
        self.hote = adresse_locale(reglage("ollama.hote", OLLAMA_DEFAUT))
        self.modele = reglage("ollama.modele", "qwen3.5:4b")
        # Grand modele Ollama Cloud (gratuit, compte Ollama connecte) : la conversation y
        # gagne en comprehension. S'il ne repond pas (reseau, quota), le modele local
        # reprend la main pendant 10 minutes, sans que l'utilisateur ait rien a faire.
        if reglage("ollama.cerveau_cloud", False):
            self.secours = self.modele
            self.modele = str(reglage("ollama.modele_cloud", "gpt-oss:120b-cloud"))
        else:
            self.secours = None
        self._cloud_en_pause_jusqu = 0.0
        # Ollama decharge un modele inactif apres 5 min : la question suivante paie
        # alors le rechargement depuis le disque (30 s et plus). On le garde charge.
        self.garder_charge = str(reglage("ollama.garder_charge", "30m") or "30m")

    def prechauffer(self, systeme=""):
        """Charge le modele sur le GPU et met le prompt systeme en cache, pour que
        la premiere vraie question ne paie ni le chargement ni la lecture du prompt."""
        import requests
        systeme = tri_cloud.pour_modele(systeme, self.modele_cloud_actif())
        messages = ([{"role": "system", "content": systeme}] if systeme else []) + [
            {"role": "user", "content": "Bonjour."}]
        debut = time.monotonic()
        r = requests.post(f"{self.hote}/api/chat", timeout=180, json={
            "model": self.modele, "messages": messages, "stream": False,
            "think": reflexion_ollama(self.modele),
            "keep_alive": self.garder_charge,
            "options": self._options(num_predict=1)})
        r.raise_for_status()
        LOG.info("ollama: modele %s prechauffe en %.1fs", self.modele, time.monotonic() - debut)

    def disponible(self):
        try:
            import requests
            requests.get(f"{self.hote}/api/version", timeout=3)
            return True
        except Exception:
            return False

    # -- traduction historique Anthropic -> messages Ollama --
    def _traduire(self, systeme, historique):
        messages = [{"role": "system", "content": systeme}]
        for m in historique:
            role, contenu = m.get("role"), m.get("content")
            if role == "user":
                if isinstance(contenu, str):
                    messages.append({"role": "user", "content": contenu})
                else:
                    for item in contenu or []:
                        if not isinstance(item, dict):
                            continue
                        if item.get("type") == "tool_result":
                            c = item.get("content")
                            if isinstance(c, list):   # bloc image
                                c = "[image capturee — la vision n'est pas disponible en mode local]"
                            messages.append({"role": "tool", "content": str(c)})
                        elif item.get("type") == "image":
                            messages.append({"role": "user",
                                             "content": "[image — vision indisponible en local]"})
            else:  # assistant
                if isinstance(contenu, str):
                    messages.append({"role": "assistant", "content": contenu})
                else:
                    texte = " ".join(b.text for b in (contenu or [])
                                     if getattr(b, "type", None) == "text" and b.text)
                    appels = [b for b in (contenu or []) if getattr(b, "type", None) == "tool_use"]
                    msg = {"role": "assistant", "content": texte}
                    if appels:
                        msg["tool_calls"] = [
                            {"function": {"name": b.name, "arguments": b.input or {}}}
                            for b in appels]
                    messages.append(msg)
        return messages

    def _outils(self, outils):
        return [{"type": "function", "function": {
            "name": o["name"], "description": o["description"],
            "parameters": o.get("input_schema", {"type": "object", "properties": {}})}}
            for o in outils]

    def _modele_actif(self):
        if self.secours and (getattr(self._appel, "local", False)
                             or time.monotonic() < self._cloud_en_pause_jusqu):
            return self.secours
        return self.modele

    def modele_cloud_actif(self):
        return est_cloud(self._modele_actif())

    def _options(self, **autres):
        """Options de l'appel. Pas de couches pour un modele qui ne tourne pas ici."""
        return {"temperature": 0.3, "num_ctx": contexte_ollama(), **autres,
                **({} if self.modele_cloud_actif() else couches_gpu())}

    def _preparer(self, systeme, historique):
        """Tri de confidentialite de cet appel : ce qui est sensible reste sur le PC."""
        self._appel.local = False
        if not self.modele_cloud_actif():
            return tri_cloud.pour_modele(systeme, False), historique
        rester, public = tri_cloud.trier(historique)
        if rester:
            LOG.info("confidentialite : demande sensible, modele local %s", self.secours)
            self._appel.local = True
            return tri_cloud.pour_modele(systeme, False), historique
        return tri_cloud.pour_modele(systeme, True), public

    def _repli(self, erreur):
        """Le grand modele cloud a echoue : bascule sur le local pour 10 min. Vrai si repli."""
        if not self.secours or self._modele_actif() == self.secours:
            return False
        LOG.warning("ollama: %s indisponible (%s), repli sur %s", self.modele, erreur, self.secours)
        self._cloud_en_pause_jusqu = time.monotonic() + 600
        return True

    def _chat(self, messages, tools, nudge=None):
        try:
            return self._chat_modele(messages, tools, nudge)
        except Exception as e:
            if self._repli(e):
                return self._chat_modele(messages, tools, nudge)
            raise

    def _chat_modele(self, messages, tools, nudge=None):
        import requests
        if nudge:
            messages = messages + [{"role": "user", "content": nudge}]
        # think=false : desactive le "raisonnement" natif (qwen3.5, etc.). Sinon le
        # modele est tres lent et rend parfois ses appels d'outils en texte au lieu
        # de les executer. Un modele sans thinking ignore ce parametre.
        corps = {
            "model": self._modele_actif(), "messages": messages, "tools": tools,
            "stream": False, "think": reflexion_ollama(self._modele_actif()),
            "keep_alive": self.garder_charge, "options": self._options()}
        if not tools:
            corps.pop("tools")
        r = requests.post(f"{self.hote}/api/chat", timeout=DELAI_REPONSE, json=corps)
        r.raise_for_status()
        donnees = r.json()
        if donnees.get("error"):
            raise RuntimeError(f"Ollama : {donnees['error']}")
        return donnees

    def _chat_flux(self, messages, tools, sur_texte):
        """_chat en streaming (NDJSON) : renvoie la meme forme qu'un appel complet."""
        try:
            return self._chat_flux_modele(messages, tools, sur_texte)
        except Exception as e:
            if self._repli(e):
                return self._chat_flux_modele(messages, tools, sur_texte)
            raise

    def _chat_flux_modele(self, messages, tools, sur_texte):
        import requests
        corps = {
            "model": self._modele_actif(), "messages": messages, "tools": tools,
            "stream": True, "think": reflexion_ollama(self._modele_actif()),
            "keep_alive": self.garder_charge, "options": self._options()}
        if not tools:
            corps.pop("tools")
        texte, appels = [], []
        with requests.post(f"{self.hote}/api/chat", timeout=DELAI_REPONSE, json=corps,
                           stream=True) as r:
            r.raise_for_status()
            for ligne in r.iter_lines():
                if not ligne:
                    continue
                morceau = json.loads(ligne)
                if morceau.get("error"):
                    raise RuntimeError(f"Ollama : {morceau['error']}")
                msg = morceau.get("message") or {}
                if msg.get("content"):
                    texte.append(msg["content"])
                    sur_texte(msg["content"])
                appels.extend(msg.get("tool_calls") or [])
                if morceau.get("done"):
                    break
        return {"message": {"content": "".join(texte), "tool_calls": appels}}

    def repondre_flux(self, systeme, historique, outils, sur_texte):
        systeme_appel, historique_appel = self._preparer(systeme, historique)
        messages = self._traduire(systeme_appel, historique_appel)
        seuil = int(reglage("routage.seuil_contexte_lourd", 12000))
        taille = sum(len(m.get("content", "")) for m in messages
                     if isinstance(m.get("content", ""), str))
        if taille > seuil and not self.modele_cloud_actif():
            # Contexte lourd : demande de bascule cloud, gere par le chemin complet.
            return super().repondre_flux(systeme, historique, outils, sur_texte)
        emis = []

        def relais(fragment):
            emis.append(fragment)
            sur_texte(fragment)

        try:
            return self._parser(self._chat_flux(messages, self._outils(outils), relais))
        except Exception as e:
            if emis:
                LOG.warning("ollama: flux interrompu apres %d fragments (%s)", len(emis), e)
                return Reponse("end", [Bloc("text", text="".join(emis))])
            LOG.warning("ollama: flux en echec (%s), repli sur l'appel complet", e)
            return super().repondre_flux(systeme, historique, outils, sur_texte)

    def _parser(self, rep):
        msg = rep.get("message", {}) or {}
        blocs = []
        texte = (msg.get("content") or "").strip()
        if texte:
            blocs.append(Bloc("text", text=texte))
        for i, tc in enumerate(msg.get("tool_calls") or []):
            fn = tc.get("function", {}) or {}
            args = fn.get("arguments", {})
            if isinstance(args, str):
                args = json.loads(args)   # peut lever -> gere par le retry
            blocs.append(Bloc("tool_use", id=f"call_{i}", name=fn.get("name"), input=args or {}))
        stop = "tool_use" if any(b.type == "tool_use" for b in blocs) else "end"
        return Reponse(stop, blocs)

    def repondre(self, systeme, historique, outils):
        systeme_appel, historique_appel = self._preparer(systeme, historique)
        messages = self._traduire(systeme_appel, historique_appel)
        tools = self._outils(outils)

        # 1. Vérification du contexte lourd
        seuil = int(reglage("routage.seuil_contexte_lourd", 12000))
        taille_contexte = sum(len(m.get("content", "")) for m in messages if isinstance(m.get("content", ""), str))

        if taille_contexte > seuil and not self.modele_cloud_actif():
            LOG.info("ollama: contexte lourd détecté (%d caractères > seuil %d)", taille_contexte, seuil)
            if demander_confirmation_cloud("contexte lourd"):
                LOG.info("Routeur: basculement cloud autorisé pour contexte lourd. Appel de freellmpool/cloud.")
                return fournisseur_cloud().repondre(systeme, historique, outils)
            else:
                LOG.info("Routeur: basculement cloud refusé. Tentative forcée en local.")
                try:
                    return self._parser(self._chat(messages, tools))
                except Exception as e:
                    LOG.warning("ollama: échec en local sur contexte lourd après refus du cloud: %s", e)
                    return Reponse("end", [Bloc("text", text=(
                        "Je reste en local, mais je ne peux pas traiter cette demande car elle est trop lourde."))])

        # 2. Exécution locale normale avec repli cloud sur confirmation en cas d'échec
        try:
            return self._parser(self._chat(messages, tools))
        except Exception as e:
            import requests
            est_connexion = isinstance(e, (ConnectionError, requests.exceptions.ConnectionError, requests.exceptions.Timeout))
            if est_connexion:
                LOG.warning("ollama: service local non joignable (%s), passage immédiat au basculement", e)
            else:
                LOG.warning("ollama: 1er essai en échec (%s), retry plus directif", e)
                nudge = ("Rappel : pour agir, appelle l'outil approprié via un tool call "
                         "avec des arguments JSON valides ; sinon réponds simplement en texte.")
                try:
                    return self._parser(self._chat(messages, tools, nudge=nudge))
                except Exception as e_retry:
                    LOG.exception("ollama: échec après retry")
            if demander_confirmation_cloud("échec du modèle local"):
                LOG.info("Routeur: basculement cloud autorisé après échec local. Appel de freellmpool/cloud.")
                try:
                    return fournisseur_cloud().repondre(systeme, historique, outils)
                except Exception as err_cloud:
                    LOG.exception("Échec également du fournisseur cloud: %s", err_cloud)
                    return Reponse("end", [Bloc("text", text=(
                        f"Le modèle local et le cloud ont tous deux échoué : {err_cloud}"))])
            else:
                LOG.info("Routeur: basculement cloud refusé après échec local. Maintien en local.")
                return Reponse("end", [Bloc("text", text=(
                    "Je reste en local, mais je ne peux pas traiter cette demande car le modèle local a échoué."))])


# --------------------------------------------------------------- fabrique

_LLM = None


def llm():
    """Provider LLM courant selon le mode (local | hybride | qualite).

    - local   : Ollama.
    - hybride : cloud economique (OpenAI par defaut) - reflexes + vision.
    - qualite : cloud fort (GPT-6 Astra par defaut)."""
    global _LLM
    if _LLM is None:
        from core.routage import mode_actuel
        m = mode_actuel()
        if m == "local":
            _LLM = OllamaProvider()
        else:
            qualite = m == "qualite"
            if cloud.fournisseur() == "openai":
                _LLM = OpenAIProvider(cloud.modele(qualite=qualite), qualite=qualite)
            else:
                _LLM = ClaudeProvider(cloud.modele(qualite=qualite))
            if not _LLM.disponible():
                # Mode cloud sans cle : on repond en local plutot que d'echouer a chaque
                # demande (« cle non configuree »).
                LOG.warning("mode %s sans cle cloud : repli sur le modele local", m)
                _LLM = OllamaProvider()
        LOG.info("provider LLM : %s (mode %s, modele %s)",
                 _LLM.nom, m, getattr(_LLM, "modele", "-"))
    return _LLM


def reinitialiser():
    """Force la reconstruction du provider au prochain llm() (apres un switch de mode)."""
    global _LLM
    _LLM = None
