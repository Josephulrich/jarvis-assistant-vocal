# Schémas électroniques à la voix (SchemDraw)

Jarvis dessine de **vrais schémas de circuit** avec les symboles normalisés : résistances,
condensateurs, bobines, diodes, LED, transistors bipolaires, MOSFET, IGBT, amplis op,
transformateurs, ponts de diodes, sources… reliés par des fils. Ce ne sont jamais des
diagrammes en blocs. Code : `tools/schema_electronique.py` et `core/schema_executer.py` ;
vue HUD : `web/hud_schema.html`.

## Ce que tu peux dire

| Demande | Effet |
|---|---|
| « fais-moi le schéma d'une commande de MOSFET » | nouveau schéma |
| « dessine un diviseur de tension » | nouveau schéma |
| « schéma d'un redressement avec transformateur » | nouveau schéma |
| « ajoute une résistance de pull-up » | modifie le schéma affiché |
| « remplace le bipolaire par un MOSFET » | modifie le schéma affiché |
| « mets un condensateur de découplage » | modifie le schéma affiché |
| « montre-moi mes schémas » | ouvre la vue et la galerie |

Une modification n'est comprise comme telle que dans les 30 minutes qui suivent le dernier
schéma. Chaque version est gardée : rien n'est écrasé.

## Écris, lance, répare

1. Le modèle de langage écrit un script SchemDraw. La consigne `SYSTEME_SCHEMA` contient
   six exemples vérifiés : diviseur, LED, MOSFET, ampli op, relais et redresseur.
2. Le script tourne dans un **processus à part**, avec un délai limité.
3. Avant d'enregistrer, l'exécuteur refuse un schéma faux ou illisible :
   - pas de vrais composants, seulement des blocs ou du texte ;
   - composants qui se chevauchent ;
   - fil qui traverse ou court-circuite un composant ;
   - fil en diagonale, fil qui pend dans le vide, fils superposés ;
   - borne de composant reliée à rien.
4. Chaque erreur est renvoyée au modèle avec un conseil, et il corrige. Au bout de
   `schema.tentatives` essais, Jarvis dit honnêtement qu'il n'a pas réussi.

Ces contrôles portent sur la **forme** du schéma, pas sur son exactitude électrique : un
circuit propre peut rester électriquement discutable (une LED sans résistance, par
exemple). Relis toujours le schéma avant de câbler.

## Sécurité

Le code écrit par le modèle n'est pas digne de confiance. Sans Docker, il est contenu
de plusieurs façons à la fois :

- **Contrôle statique avant exécution :**
  - aucun import ;
  - aucun nom ni attribut commençant par `_` ;
  - pas d'accès aux cadres d'exécution (`gi_frame`, `f_globals`…) ;
  - pas de `open`, `eval`, `exec`, `getattr` ;
  - pas de `.save()`, `.format()`, ni d'argument `file=`.
- **Ce que le script voit :** seulement `schemdraw.Drawing`, les classes de composants
  sous `elm`, `math` et quelques fonctions sûres (`range`, `len`, `min`…). Ni `os`, ni
  `sys`, ni le module schemdraw complet.
- **Le processus :** `python -I`, environnement vide, dossier de travail jetable, délai
  `schema.timeout`.
- **Le fichier :** c'est l'exécuteur, pas le script, qui écrit le SVG.

Le SVG est affiché dans des `<img>`, où aucun script ne peut s'exécuter. Le texte des
étiquettes est échappé.

L'outil est de niveau **N1** : il n'agit sur rien et écrit seulement dans `output/schemas/`.
Il n'est pas exposé au MCP.

## Fichiers produits

Dans `output/schemas/` :

- `<nom>-<date>.svg`, le schéma vectoriel (net à toutes les tailles, ouvrable dans un navigateur, Inkscape…) ;
- `<nom>-<date>.py`, le script SchemDraw, pour le retravailler à la main.

Le PNG n'est pas produit : il demanderait matplotlib en plus.

## Réglages (`config.yaml`, section `schema`)

| Clé | Défaut | Rôle |
|---|---|---|
| `norme` | `iec` | Symboles européens (résistance rectangulaire) ; `ieee` pour les américains. |
| `modele_ollama` | `cad.modele_ollama` | Modèle qui écrit le script en mode local. |
| `tentatives` | 4 | Nombre d'essais de la boucle écris, lance, répare. |
| `timeout` | 30 | Secondes maximum d'exécution d'un script. |
| `affichage` | `hud` | `hud` pour la vue « Schéma », `visionneuse` pour l'application des `.svg`. |
| `dossier` | `output/schemas` | Dossier de sortie. |

## Fiabilité selon le modèle

Mesures du 13 octobre 2026, en mode local, sur une RTX 4070 :

- **Circuits proches des exemples** (commande de MOSFET, diviseur, redressement avec
  transformateur, IGBT, alimentation 5 V, relais par NPN) : réussis du premier coup, en
  10 à 30 s, avec qwen2.5-coder:7b.
- **Circuits inédits** (filtre RC, LED sur NPN, comparateur, potentiomètre, hacheur buck,
  bouton avec pull-up, alimentation, IGBT) : entre 2 et 4 sur 8 selon les passages, avec
  qwen2.5-coder:7b. Les échecs sont **honnêtes** : le validateur refuse le schéma faux et
  Jarvis le dit, plutôt que d'afficher un dessin trompeur.
- **qwen3:8b** fait moins bien (0 sur 8 : il invente des attributs). Ne l'utilise pas ici.
- **Modes hybride et qualité :** c'est le modèle cloud configuré qui écrit le script. Il
  devrait être nettement plus fiable, mais ce n'est pas mesuré : aucun appel payant n'a été fait.

## Tester

Sans la voix :

```powershell
uv run python -m tools.schema_electronique "dessine un diviseur de tension 12 V vers 5 V"
```

À la voix : « Hey Jarvis, dessine un diviseur de tension », puis « ajoute une LED sur la
sortie ». La vue « Schéma » s'ouvre (http://127.0.0.1:8770/schema) avec le schéma sur fond
blanc, la liste des composants et la galerie des versions.

Tests automatiques, sans modèle ni fenêtre :

```powershell
uv run pytest tests/test_schema_electronique.py -q
```
