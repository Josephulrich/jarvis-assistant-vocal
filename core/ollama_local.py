"""Appels de génération limités à une instance Ollama locale."""
from __future__ import annotations

import json
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from core.config import OLLAMA_DEFAUT, adresse_locale, reglage


def discuter(systeme: str, utilisateur: str, *, modele: str = "",
             format_json: bool | dict = False, timeout: int = 120,
             contexte: int | None = None) -> str:
    """Interroge Ollama sur localhost et renvoie seulement son texte."""
    hote = adresse_locale(reglage("ollama.hote", OLLAMA_DEFAUT))
    url = urlsplit(hote)
    if (url.scheme != "http" or url.hostname not in {"localhost", "127.0.0.1", "::1"}
            or url.username or url.password or url.query or url.fragment):
        raise ValueError("Ollama doit être configuré sur cette machine (localhost).")
    modele = str(modele or reglage("ollama.modele", "") or "").strip()
    if not modele:
        raise ValueError("Aucun modèle Ollama n'est configuré (ollama.modele).")

    from core.llm import reflexion_ollama
    corps = {
        "model": modele,
        "messages": [
            {"role": "system", "content": systeme},
            {"role": "user", "content": utilisateur},
        ],
        "stream": False,
        "think": reflexion_ollama(),
        "options": {"temperature": 0},
    }
    if format_json:
        corps["format"] = format_json if isinstance(format_json, dict) else "json"
    if contexte is not None:
        corps["options"]["num_ctx"] = max(2048, min(int(contexte), 32768))
    elif modele == str(reglage("ollama.modele", "") or "").strip():
        from core.llm import contexte_ollama, couches_gpu  # memes options : pas de rechargement
        corps["options"].update(num_ctx=contexte_ollama(), **couches_gpu())
    requete = Request(
        f"{hote.rstrip('/')}/api/chat",
        data=json.dumps(corps, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(requete, timeout=max(1, min(int(timeout), 600))) as reponse:
            resultat = json.loads(reponse.read().decode("utf-8"))
    except (URLError, TimeoutError, OSError, json.JSONDecodeError) as erreur:
        raise RuntimeError(f"Ollama local est indisponible : {erreur}") from erreur
    contenu = (resultat.get("message") or {}).get("content")
    if not isinstance(contenu, str) or not contenu.strip():
        raise RuntimeError("Ollama n'a renvoyé aucun texte.")
    return contenu.strip()
