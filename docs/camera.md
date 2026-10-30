# Vision par webcam

Montre quelque chose à la webcam et demande :

- « C'est quoi ce composant que je tiens ? »
- « Lis cette étiquette. »
- « Tu vois ma carte électronique ? Il manque quelque chose ? »

Jarvis dit « Je regarde. Montre-le bien devant la caméra. », prend **une** photo, éteint
la webcam aussitôt, puis répond. Compte environ 3 s pour la photo (ouverture de la
webcam et réglage de l'exposition) et quelques secondes pour l'analyse.

## Où part l'image

| Mode | Analyse |
|---|---|
| `local` | modèle local d'Ollama (`ollama.modele_vision`, sinon `ollama.modele` : `qwen3.5` voit les images). Rien ne part sur Internet ; le cloud n'est utilisé qu'avec ton accord explicite si le modèle local échoue. |
| `hybride`, `qualite` | modèle de vision du fournisseur cloud configuré |

La photo reste en mémoire : elle n'est **jamais enregistrée** sur le disque.

## Protections

La caméra est un capteur privé (voir `CLAUDE.md`) :

- jamais exposée au serveur MCP ;
- refusée depuis un satellite : on ne photographie pas le bureau depuis la cuisine ;
- refusée depuis l'iPhone, même si elle est ajoutée par erreur à
  `pont_iphone.domotique_distante` ;
- après la lecture d'un contenu externe (mail, page web), elle demande confirmation :
  un texte piégé ne peut pas allumer la caméra.

## Si ça ne marche pas

| Message | Cause |
|---|---|
| « La webcam est déjà utilisée par le contrôle par gestes » | les gestes tiennent la webcam : dis « coupe les gestes », puis redemande |
| « Je n'arrive pas à ouvrir la webcam » | webcam débranchée ou prise par une autre application (visio) |
| « La caméra n'est pas disponible sur cette machine » | OpenCV absent (Windows ARM64) |

Réglage : `camera.device`, l'index de la webcam (par défaut celui des gestes, `0`).

La vision de l'**écran** profite du même modèle local : en mode `local`, « qu'est-ce
qu'il y a sur mon écran ? » fonctionne désormais sans cloud.
