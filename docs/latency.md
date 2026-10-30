# Faire *paraître* l'assistant rapide (UX vocale)

Le savoir-faire le plus important d'un assistant vocal n'est pas d'être rapide, c'est
de **ne jamais laisser un silence**. Un humain qui réfléchit dit « alors… » ; un
assistant qui se tait pendant 3 secondes paraît cassé. Ce document décrit les
techniques utilisées (ou prévues) dans Jarvis, avec du vrai code du projet.

**Objectif chiffré :** premier son en **moins de 1,5 s** après la fin de ta phrase.

Légende : ✅ implémenté · 🟡 infra présente, à brancher · 🗺️ roadmap.

## Le pipeline (où part le temps)

```mermaid
flowchart LR
    A[fin de parole] --> B[STT Whisper]
    B --> C[LLM 1er token]
    C --> D[TTS 1er son]
    D --> E[🔊 audio]
    B -. accusé immédiat .-> D
```

Chaque flèche est une source de latence. L'astuce : **remplir les trous** au lieu de
les raccourcir.

## 1. Accusé de réception immédiat ✅

Dès que l'intention est comprise (un appel d'outil lent arrive), Jarvis dit une phrase
courte **avant** de lancer l'outil et le tour LLM suivant. Le silence est l'ennemi, pas
la latence.

```python
# jarvis.py — repondre(), quand le LLM demande un outil "lent"
if (not accuse_donne and any(n in registre.noms_lents() for n in noms)):
    accuse_donne = True
    fil_accuse = threading.Thread(
        target=dire, args=(registre.phrase_attente(noms),), daemon=True)
    fil_accuse.start()          # « Je regarde ton écran. » pendant que l'outil tourne
```

Un outil se déclare « lent » avec sa propre phrase d'attente :

```python
@outil(nom="capture_screen", lent=True, phrase_attente="Je regarde ton écran.", ...)
```

## 2. Varier les phrases d'attente 🟡

Aujourd'hui chaque outil lent a **une** phrase d'attente fixe (`phrase_attente`).
Répétée, elle sonne robotique. Amélioration : tirer au hasard dans une liste, adaptée à
la personnalité active.

```python
# Idée : phrase_attente devient une liste, et on pioche
import random
ATTENTE = {
    "jarvis_sarcastique": ["Un instant.", "J'y suis presque.", "Deux secondes."],
    "neutre":             ["Un instant.", "Je m'en occupe.", "Ça arrive."],
}
def phrase_attente(mode):
    return random.choice(ATTENTE[mode])   # varie -> moins d'effet robot
```

## 3. Parole en flux de bout en bout ✅ (le plus gros gain perçu)

Jarvis **commence à parler dès la première phrase** du modèle, sans attendre la
réponse complète. Les trois fournisseurs streament (`repondre_flux` dans
`core/llm.py` : OpenAI, Claude, Ollama) ; un fournisseur sans streaming retombe sur
la réponse complète.

```python
# jarvis.py — repondre() : le texte du modèle part à la voix au fil de l'eau
flux = _parole_en_flux(appels_outils, attendre_accuse)     # core/parole_flux.py
reponse = fournisseur.repondre_flux(systeme, historique, schemas, flux)
```

`core/parole_flux.py` découpe le flux en phrases et tient **deux fils** : l'un
synthétise la phrase suivante pendant que l'autre joue la courante (pas de blanc entre
les phrases). Les garde-fous de la réponse finale s'appliquent **phrase par phrase,
avant de parler** :

- la première phrase perd ses amorces artificielles (« Un instant… ») ;
- si aucun outil n'a tourné et qu'une phrase prétend une action (« c'est fait »),
  Jarvis se tait avant de la dire et prononce l'aveu de `core/honnetete.py`.

Si le modèle parle avant d'appeler un outil (« je regarde ça »), la phrase finit de se
dire **pendant** que l'outil tourne et remplace l'accusé de réception.

Réglage : `assistant.parole_en_flux` (vrai par défaut). Mesure dans `logs/jarvis.log` :
`latence premier son`.

## 4. Combler les trous longs 🗺️

Pendant un outil vraiment lent (recherche web, navigateur, appel API), au-delà d'un
seuil, glisser une phrase de progression naturelle :

```python
# Idée : un timer pendant l'exécution de l'outil
def avec_progression(fn, seuil=4.0, phrase="Je cherche encore, deux secondes."):
    t = threading.Timer(seuil, lambda: dire(phrase))
    t.start()
    try:    return fn()
    finally: t.cancel()
```

## 5. Réponses courtes par défaut ✅

En vocal, on veut 1 à 3 phrases sauf demande de détails. Moins de tokens = moins
d'attente ET meilleure UX. C'est cadré par le prompt système :

```
« Va à l'essentiel : donne d'abord l'information la plus importante, en une à trois
  phrases, sauf si on te demande des détails. »
```

## 6. Mesurer (sinon on optimise à l'aveugle) ✅

Les durées STT, LLM et outils sont inscrites dans `logs/jarvis.log`, sans y recopier
les arguments ni le résultat potentiellement sensible. Cela permet de savoir où
part le temps sans transformer les journaux en historique personnel :

```python
import time
t0 = time.time()
texte_dit = transcrire(audio);       LOG.info("latence STT %.2fs", time.time()-t0)
reponse   = provider.repondre(...);  LOG.info("latence LLM %.2fs", time.time()-t0)
# Chaque outil journalise aussi sa durée et son type de résultat, pas son contenu.
```

Cible : `TTS 1er son` < **1,5 s**. Si c'est le LLM qui domine → réponses plus courtes
ou modèle plus rapide (Haiku, ou `qwen3.5:4b` en local). Si c'est le TTS → voix plus
rapide (ElevenLabs Flash, Piper). Si c'est le STT → `faster-whisper` sur GPU, `beam_size=1`.

## Récapitulatif des priorités

1. **Accusé immédiat** (✅) — supprime le silence, l'effet le plus fort.
2. **Parole en flux** (✅) — le plus gros gain de latence perçue.
3. **Réponses courtes** (✅) — gratuit, aide partout.
4. **Varier l'attente** (🟡) + **combler les trous** (🗺️) — le vernis anti-robot.
5. **Mesurer** (✅) — pour viser le 1,5 s et savoir quoi optimiser.
