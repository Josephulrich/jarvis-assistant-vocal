# CAO à la voix (CadQuery + aperçu 3D)

Jarvis conçoit un objet à partir d'une description, l'affiche en 3D, en discute avec
toi, et ne crée le fichier **STEP** (ouvrable dans SolidWorks, Fusion, FreeCAD…)
qu'après ta validation.

```
1. Aperçu 3D      « conçois… » -> conteneur Docker isolé -> aperçu affiché (aucun fichier final)
2. Ta validation  « rallonge la vis », « éclate la vue sur Z »… puis Jarvis demande « tu valides ? »
3. Fichier STEP   « oui » -> output/cad/<objet>-<date>.step (+ script .py)
```

Les trois étapes sont affichées en haut de la fenêtre d'aperçu. Avant le « oui », seuls
des fichiers d'aperçu temporaires existent (`output/cad/.travail/`).

## Pièce simple ou objet complexe

Jarvis décide seul selon l'objet nommé en premier dans la demande
(`core/cad_bibliotheque.py`, `classer`) :

| Demande | Décision | Ce que fait Jarvis |
|---|---|---|
| vis, écrou, rondelle, support, équerre, plaque, entretoise, boîtier, engrenage… (ou des cotes précises) | **simple** | il la modélise (CadQuery) et l'affiche |
| moteur, mécanisme, réducteur, boîte de vitesses, robot, hélicoptère, prothèse, PCB… | **complexe** | il **ne la modélise pas** : il ouvre GrabCAD dans Brave sur la recherche en anglais |
| ni l'un ni l'autre (« un truc pour tenir mon téléphone ») | **doute** | il demande : « C'est une pièce simple à concevoir, ou un objet complexe que je vais chercher dans une bibliothèque ? » |

« un support de moteur » est un support (simple) ; « un moteur avec son support » est un
moteur (complexe). Réponds à la question par « une pièce simple » ou « un objet complexe »
(ou « cherche-le dans la bibliothèque »), dans les 3 minutes.

Les termes anglais sont traduits par le modèle de conversation (« moteur quatre temps » →
`four stroke engine`, « boîte de vitesses 5 rapports » → `5 speed manual gearbox`), avec un
lexique de secours s'il ne répond pas. Exemple d'URL ouverte :
`https://grabcad.com/library?query=four+stroke+engine`. Tu choisis et télécharges toi-même
le modèle (GrabCAD demande un compte).

## Visualiseur 3D universel

« affiche le moteur de mes téléchargements », « ouvre C:\\Projets\\pompe.step »,
« affiche le fichier que j'ai téléchargé » (`afficher_fichier_3d`) : Jarvis ouvre le
fichier dans l'aperçu 3D (filaire cyan, rotation et zoom à la souris).

| Format | Lecture | Pièces |
|---|---|---|
| **STEP / STP** | conversion en maillage dans le conteneur (OpenCascade) | assemblage : pièces **nommées** (« Crank Shaft », « Piston ring 2 »…) |
| **IGES / IGS**, **BREP** | conversion dans le conteneur | un corps solide = une pièce |
| **STL** | direct | maillage unique, découpé par la page en parties séparées |
| **OBJ** | direct | chaque objet / groupe (`o`, `g`) = une pièce |
| **PLY**, **OFF** | direct | découpé en parties séparées |
| **ZIP** | le meilleur fichier 3D de l'archive (CAO avant maillage) | selon le format |

Plusieurs pièces : légende et **vue éclatée** (curseur, Tout / X / Y / Z, ou « éclate la
vue sur l'axe Z ») ; un grand assemblage reste lisible (la pile éclatée est comprimée à
environ trois fois la taille du modèle). Pièce unique : rotation seule.

**Formats natifs fermés** (SolidWorks `.sldprt` / `.sldasm`, Inventor, CATIA, Fusion 360,
Creo, NX, Parasolid…) : aucun lecteur libre n'existe. Jarvis le dit et explique comment
l'exporter en STEP (SolidWorks : Fichier, Enregistrer sous, STEP AP214). Un zip GrabCAD qui
ne contient que des fichiers SolidWorks est dans ce cas. GLB, glTF, 3MF, FBX : pas encore lus.

Sans chemin, Jarvis cherche dans Téléchargements (et ses sous-dossiers directs) le fichier
dont le nom correspond (mots français traduits : « moteur » trouve `4 Stroke Engine.STEP`,
« vilebrequin » `Crank Shaft.STL`), en préférant un STEP à un STL et le nom le plus court,
sinon le plus récent. Rien n'est modifié : l'aperçu travaille sur une copie.

Testé sur un vrai moteur quatre temps SolidWorks exporté en STEP (29 pièces : vilebrequin,
4 bielles et chapeaux, 4 pistons, axes et 12 segments) : conversion et affichage en 5 s.

## Prérequis

- **Docker Desktop** démarré.
- L'image `jarvis-cadquery` (Python 3.12 + CadQuery 2.5.2), construite une fois :
  ```powershell
  docker build -t jarvis-cadquery docker/cad
  ```
- En mode local, un modèle de code dans Ollama est conseillé :
  `ollama pull qwen2.5-coder:7b`, puis `cad.modele_ollama` dans `config.yaml`.

## Ce que tu peux dire

| Tu dis | Outil |
|---|---|
| « modélise une vis M12, pas 1,75, diamètre inférieur 9,85, longueur 50 » | `concevoir_piece` (simple) |
| « conçois un moteur quatre temps » | `concevoir_piece` → GrabCAD |
| « cherche un réducteur sur GrabCAD », « trouve-moi un modèle 3D de pompe » | `chercher_modele_3d` |
| « affiche le fichier que j'ai téléchargé » | `afficher_fichier_3d` |
| « rallonge la vis de 10 mm », « non, ajoute un trou central de 10 mm » | `modifier_piece` |
| « éclate la vue sur l'axe Z », « rassemble » | `vue_eclatee` |
| « oui », « je valide », « c'est bon », « exporte le STEP » | `valider_piece` |
| « non » (sans dire quoi changer) | `refuser_apercu` |
| « montre-moi la pièce » | `afficher_apercu_piece` |

Toutes ces phrases sont routées directement, sans passer par le modèle de conversation
(pas de « baratin »), et le résultat de ces outils est dit tel quel. Un simple « oui » ou
« non » ne vaut réponse que dans les 10 minutes qui suivent « tu valides ? ». Si une
modification échoue, l'aperçu précédent reste affiché et validable.

## Visserie à filetage réel

`vis`, `ecrou` et `rondelle` sont des formes à part entière : filetage hélicoïdal ISO réel
(profil à 60°), tête hexagonale, cylindrique (CHC, six pans creux), fraisée ou tige
filetée ; écrou taraudé. Les cotes que tu dictes (diamètre nominal, diamètre inférieur,
pas, longueur) sont **imposées par Jarvis** même si le modèle les oublie. Le code de la
visserie (`docker/cad/visserie.py`) est recopié dans le script exporté, qui reste
utilisable avec CadQuery seul.

## Mémoire graphique (8 Go)

Le modèle de conversation, celui de la CAO et Whisper ne tiennent pas ensemble sur une
carte de 8 Go : Ollama déborde alors sur le processeur et chaque réponse prend plusieurs
minutes. Avant chaque appel, Jarvis décharge donc les autres modèles d'Ollama (le modèle
de conversation se recharge seul en quelques secondes), et ses outils de CAO ne relancent
pas le modèle de conversation pendant la conception. Réglages : `cad.timeout_modele`,
`cad.garder_modele`, `cad.reflexion`.

La modélisation tourne en tâche de fond : Jarvis répond tout de suite, ouvre la
fenêtre d'aperçu (`http://127.0.0.1:8770/cad`) qui montre la progression, puis
annonce à voix haute que l'aperçu est prêt, avec l'encombrement de la pièce.

Dans la fenêtre : glisser pour tourner, molette pour zoomer, clic droit pour
déplacer. La pièce tourne seule quand on ne la touche pas. Le bouton
**Valider · exporter STEP** fait la même chose que « valide la pièce ».

## Maquettes à plusieurs composants (PCB, prothèse, robot…)

Pour un objet complexe, le modèle ne code pas : il fait l'**ingénieur** et renvoie une
**nomenclature** (composants réels, formes simples, dimensions en mm). Il place chaque
pièce **par relation** (« sur le châssis, dessus », « à l'arrière du fuselage », avec un
décalage) et Jarvis calcule les coordonnées exactes, rotations comprises : un petit
modèle décrit bien des relations, mal des coordonnées. Jarvis construit ensuite la
géométrie (`core/cad_assemblage.py`) :

1. la nomenclature est vérifiée (formes, dimensions, limites) ; une erreur est renvoyée
   au modèle, qui corrige ;
2. les composants posés au même endroit sont répartis automatiquement sur leur support
   (un boîtier qui englobe d'autres pièces reste en place) ; les déplacements sont signalés ;
3. l'aperçu montre chaque composant avec sa couleur de catégorie, une légende (survol =
   mise en évidence) et une **vue éclatée** : curseur 0–100 % et axe Tout / X / Y / Z, ou à
   la voix (« éclate la vue », « éclate sur l'axe Z », « rassemble ») ;
4. le STEP exporté est un assemblage aux composants nommés et colorés, avec à côté la
   nomenclature (`.nomenclature.json`) et le script ;
5. corrections automatiques, signalées : visserie non demandée retirée, pale/hélice/aile
   en cylindre changée en lame plate, poutre longue attachée sur un côté couchée.

En vue éclatée sur un axe, les composants sont empilés selon leur taille réelle avec un
jeu entre chacun : à 100 %, plus aucun ne se recouvre (une vis sort de son écrou). Une
pièce simple faite de plusieurs corps séparés est aussi éclatable.

Formes : boîte, cylindre, tube, sphère, cône, **ellipsoïde** (fuselage, coque),
**vis**, **écrou**, **rondelle**.

Le mode est choisi d'après la demande (PCB, carte électronique, prothèse, robot, drone,
appareil, système…). En local, `cad.modele_assemblage` (conseillé : `qwen3:8b`) établit
les nomenclatures ; il est nettement meilleur qu'un modèle de code pour ce rôle.

**Limite honnête** : c'est une maquette conceptuelle (formes simplifiées, dimensions
indicatives). Un PCB fabricable demande un schéma et un routage (KiCad), qu'elle ne
remplace pas. Pour un objet complexe (hélicoptère, machine), un modèle local de 8 milliards
de paramètres a une représentation limitée de l'objet : la première maquette est une
ébauche, que l'on corrige ensuite par la voix (« remplace le rotor par un mât portant deux
pales de 300 mm »). Compter 20 s (vis) à 2 min (système complet) par essai.

« crée-moi … », « conçois … », « modélise … », « dessine … », « fais-moi un boîtier … »
lancent la conception directement, sans passer par la conversation.

## Écris, lance, répare

1. Le modèle écrit un script qui place le solide dans `result`.
2. Un contrôle statique refuse les imports autres que `math`, l'accès aux fichiers,
   `eval`/`exec` et les attributs `__...__`.
3. Le script tourne dans le conteneur ; en cas d'erreur, le message exact (avec la
   ligne fautive) est renvoyé au modèle, avec un conseil pour les erreurs
   OpenCascade classiques. Au plus `cad.tentatives` essais.

Un script qui s'exécute peut quand même donner une pièce différente de l'intention
(un petit modèle se trompe parfois de cote) : c'est le rôle de l'aperçu, avant tout
export. Demande alors une modification, ou reformule avec les cotes principales.

## Sécurité du conteneur

`--network none`, `--read-only` (sauf un `/tmp` jetable), `--cap-drop ALL`,
`no-new-privileges`, utilisateur non root, mémoire, processus et durée limités.
Seul le dossier de travail de la pièce est monté en écriture ; l'exécuteur
(`docker/cad/executer.py`) est monté en lecture seule.

## Fichiers produits

`output/cad/<nom>-<date>.step` et, à côté, le script CadQuery `<nom>-<date>.py`
(pour le retravailler à la main). Les fichiers de travail de l'aperçu sont dans
`output/cad/.travail/`, nettoyés automatiquement à chaque nouvelle pièce.

Ajouter l'export **STL** : `cad.formats: ["step", "stl"]` dans `config.yaml`
(déjà géré par l'exécuteur). Un autre format : une ligne dans `EXPORTEURS`
(`docker/cad/executer.py`) et dans `FORMATS` (`tools/cad.py`).

## Tester sans la voix

```powershell
uv run python -m tools.cad "une plaque de 80 par 60 mm, épaisseur 4 mm, avec quatre trous de 6 mm aux coins"
```

La fenêtre d'aperçu s'ouvre ; appuie sur Entrée dans le terminal (ou sur le bouton
de la page) pour exporter le STEP.
