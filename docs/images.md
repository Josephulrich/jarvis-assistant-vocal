# Génération d'images (API NVIDIA, FLUX.1-dev)

Fonction **cloud** : la description est envoyée à l'API hébergée de NVIDIA
(build.nvidia.com). Code : `tools/images.py`, `core/images_nvidia.py`, `core/env_local.py`.

## Utilisation

« génère une image d'un robot humanoïde », « crée une illustration d'une ville futuriste
en paysage », « dessine-moi un chat astronaute », « fais-moi une photo de montagne en
portrait ». Jarvis :

1. traduit la description en un prompt anglais (le modèle local ; FLUX comprend mieux
   l'anglais ; `images.traduire: false` pour envoyer le texte tel quel) ;
2. appelle `POST https://ai.api.nvidia.com/v1/genai/black-forest-labs/flux.1-dev` ;
3. vérifie la réponse (`finishReason` = SUCCESS, contenu réellement une image), enregistre
   `output/images/<description>-<date>.jpg` et vérifie le fichier écrit ;
4. l'affiche dans la **vue image du HUD** (`http://127.0.0.1:8770/image`, fenêtre ouverte
   dès le début de la demande).

## Vue image du HUD

`web/hud_image.html`, servie par `hud.py` : style filaire cyan, comme l'aperçu CAO.

- **Génération :** anneau de progression et chrono ; ta description et le prompt anglais
  envoyé en haut.
- **Image prête :** révélée par un balayage, dans un cadre lumineux ; taille et nom du
  fichier en bas à gauche.
- **Échec :** l'erreur réelle au centre (« Aucune image créée »), jamais l'image précédente
  sous la nouvelle description.
- **Galerie :** les 30 dernières images d'`output/images` en vignettes ; clic ou flèches
  ← → ; double-clic = taille réelle ; bouton « Plein écran ».
- « montre-moi les images générées », « affiche la dernière image » rouvrent la vue
  (`afficher_images`). La fenêtre n'est pas rouverte si elle l'est déjà.
- Sécurité : seules les images d'`output/images` sont servies, désignées par leur seul nom
  (lettres, chiffres, `. _ -`, extension jpg / png / webp) ; tout autre chemin → 404.
- `images.affichage: visionneuse` dans `config.yaml` pour revenir à la visionneuse de Windows.

Formats : carré (1024 × 1024, défaut), paysage (1344 × 768 : « paysage », « fond
d'écran »), portrait (768 × 1344 : « portrait », « vertical »). « Dessine-moi un support
en L » ou tout objet mécanique / 3D reste à la CAO.

## Clé

Dans `.env` à la racine (ignoré par git, jamais versionné) :

```
FLUX1_API_KEY=nvapi-...
FLUX1_KEY_EXPIRY=2027-04-13
```

La clé n'est jamais écrite en dur, ni dans les journaux, ni dans les messages d'erreur.
Au démarrage, la console affiche sa validité ; à moins de 15 jours : « Ta clé NVIDIA expire
dans X jours » ; expirée ou absente : avertissement clair.

## Erreurs (jamais de faux succès)

| Cas | Message |
|---|---|
| Pas de réseau / délai dépassé | « Pas de connexion à l'API NVIDIA… », « n'a pas répondu en 120 secondes » |
| 401 / 403 | clé refusée (invalide ou expirée, avec la date si elle est passée) |
| 402 / 429 | crédits épuisés / limite de requêtes |
| 404 | modèle inexistant sur l'API hébergée (vérifier `images.modele`) |
| 422 | paramètres refusés, avec le détail de NVIDIA |
| 5xx | serveur NVIDIA en erreur |
| CONTENT_FILTERED | image bloquée par le filtre de contenu |

Chaque message finit par « Aucune image n'a été créée » ; rien n'est ouvert.

## Réglages (`config.yaml`, section `images`)

`modele` (chemin sur `ai.api.nvidia.com/v1/genai/`, défaut `black-forest-labs/flux.1-dev`),
`dossier`, `etapes` (1 à 50, défaut 30), `cfg_scale`, `timeout`, `traduire`.

**qwen-image** : demandé au départ, mais NVIDIA ne le propose pas en API hébergée (page
« Downloadable », point d'accès en 404 en octobre 2026). S'il est ouvert un jour, il suffit
de changer `images.modele`.
