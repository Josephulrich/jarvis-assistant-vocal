# Fichiers locaux : chercher, jouer, lire

## Chercher un fichier sur le PC (sans chemin)

« trouve ma datasheet STM32 », « où est mon CV », « ouvre le fichier du moteur »,
« cherche mon rapport de stage » (`chercher_fichier`, `tools/recherche.py`).

- **Le PC d'abord, toujours.** Internet n'est proposé que si rien n'est trouvé, et seulement
  après ton « oui » (`chercher_web`). Une demande explicite (« … sur internet ») va au web.
- **Où :** Documents, Téléchargements, Bureau, Images, Vidéos, Musique, les dossiers de projets
  du profil (`source`, `STM32CubeIDE`, `OneDrive`, `Projects`…) et `recherche.dossiers_projets`.
  Jamais tout le disque. Ignorés : `node_modules`, `.git`, `.venv`, `build`, caches…
- **Comment (tolérant) :** chaque mot est cherché séparément, dans n'importe quel ordre, en
  ignorant casse, accents, `_` et `-`. Variantes : même racine (impôt / imposition), début de
  mot ou abréviation (« décl » / déclaration), mot collé (stm32 dans `stm32f407vg`),
  synonymes et traductions (« fiche technique » → datasheet, « moteur » → engine,
  « 4 temps » → stroke, « CV » → curriculum, « carte d'identité » → CNI…). Un mot absent du
  nom compte à moitié s'il est dans le chemin (nom d'un dossier parent).
- **Pertinence :** jusqu'à 2 mots, tous doivent être trouvés ; au-delà, la plupart (60 %).
  Tri : le plus de mots trouvés, puis la qualité, puis le nom le plus court, puis le plus
  récent. Jarvis précise quand aucun fichier n'a tous les mots (« voici les plus proches »).
- **Fichiers, en profondeur :** tous les sous-dossiers sont fouillés jusqu'au fichier ; seuls
  les FICHIERS sont rendus (un dossier seulement si aucun fichier ne correspond).
- **« dans le dossier X » :** le dossier X est trouvé où qu'il soit (même enfoui), puis fouillé
  en entier : « cherche l'avis d'impôt dans le dossier Doc locatif », « qu'est-ce qu'il y a
  dans le dossier Citoyenneté FR » (fichiers les plus récents, sous-dossiers compris).
- **Résultat :** un seul → son emplacement (« Je l'ouvre ? ») ou il est ouvert si tu l'as
  demandé ; plusieurs → liste numérotée (nom + emplacement, chemins complets dans la console),
  puis « le premier », « ouvre le 3 », « montre le deuxième dans l'explorateur » ; rien →
  « Je n'ai pas trouvé ce fichier sur ton PC… Veux-tu que je cherche sur Internet ? ».
- **Ouverture selon le type :** audio / vidéo → mpv.net, image → visionneuse, PDF / Word →
  affiché et gardé en mémoire, 3D → aperçu du HUD, dossier → explorateur, autre →
  application par défaut de Windows.
- **Rapidité :** parcours direct en environ 1 s (budget `recherche.budget` = 4 s). Si c'est
  coupé ou lent, Jarvis propose l'**index** : « construis l'index des fichiers » (≈ 2 s pour
  30 000 fichiers, recherches en 0,1 s), dans `donnees/index_fichiers.sqlite` (jamais
  versionné), ignoré après 24 h. Téléchargements et Bureau restent toujours parcourus en
  direct, et sans résultat dans l'index Jarvis refait un parcours complet.


## Consulter une documentation (datasheet, manuel, notice)

1. **Ouvrir puis questionner :** « ouvre ma datasheet STM32 » (liste, « le premier »), puis
   directement « quelle est la tension d'alimentation maximale ? », « et sur quelles broches
   est USART2 TX ? » : pas besoin de redire « dans le document ». Une question sans rapport
   (« quelle heure est-il ») n'est pas envoyée au document.
2. **Décrire un problème :** « j'ai un problème, l'UART de mon STM32 ne communique pas » —
   Jarvis **trouve lui-même** la documentation du composant cité sur le PC (datasheet avant
   manuel de référence avant notice), répond avec l'info utile et **où elle est** :
   « Où : page 65, section 3 Pinouts and pin description ». Rien sur le PC → il propose de
   chercher la datasheet sur Internet (« oui »). Outil `consulter_documentation`.
3. **Page ouverte :** le PDF s'ouvre dans Brave **à la page citée** (`fichiers.ouvrir_page`).

Comment : le document est découpé en passages, chacun avec sa page et sa section ; la
question (française) est complétée de mots-clés techniques anglais (modèle local, sinon
lexique : tension → voltage, VDD ; broche → pin…) ; les passages sont classés par BM25
(un terme rare comme `USART2` ou `LQFP100` pèse plus, deux mots consécutifs de la question
aussi, le sommaire est écarté) ; le modèle répond **uniquement** d'après ces passages,
sinon « la documentation ne le dit pas dans les passages que j'ai trouvés ». Le texte des
gros PDF est mis en cache (`donnees/cache_textes`, jamais versionné) : une datasheet de
200 pages n'est lue qu'une fois. Les broches ou valeurs que le modèle proposerait de lui-même
dans les mots-clés sont écartées. Limite : la réponse vient d'un petit modèle local ; la
page ouverte sert à vérifier.

## Texte des images et des PDF scannés (OCR)

« lis le texte de l'image facture », « extrais le texte du pdf scanné contrat » (affiché
dans le Bloc-notes et enregistré dans `output/textes/`), « résume l'image… », puis des
questions (« quelle est la fréquence maximale ? »). Code : `core/ocr.py`.

- **Moteur :** Tesseract 5 (local, gratuit) via `pytesseract`, en **français + anglais**
  (`ocr.langues: fra+eng`) ; modèles dans `donnees/tessdata/` (fra, eng, osd ; jamais
  versionné). Image en niveaux de gris, agrandie si elle est petite, contraste ajusté.
- **PDF scanné :** détecté automatiquement (pas de texte avec pypdf) ; chaque page est
  rendue en image à 300 ppp par `pypdfium2`, lue par OCR, puis le texte est assemblé avec
  des repères `[page N]` (30 pages au plus, `ocr.pages_max`). Progression dans la console.
- **Honnêteté :** Jarvis précise « Texte reconnu par OCR (N mots) », signale une qualité
  faible (confiance < 60 %) ou les pages non lues ; aucun texte → « Je n'ai reconnu aucun
  texte dans… » ; Tesseract absent → message clair avec l'installation.
- « ouvre la photo… » affiche toujours l'image (visionneuse) ; « lis l'image… » en lit le texte.

**Installation (Windows) :**

```powershell
winget install --id UB-Mannheim.TesseractOCR      # https://github.com/UB-Mannheim/tesseract/wiki
uv add pytesseract pypdfium2
# français : https://github.com/tesseract-ocr/tessdata/raw/main/fra.traineddata
#            -> donnees/tessdata/ (avec eng.traineddata et osd.traineddata copiés depuis
#               C:\Program Files\Tesseract-OCR\tessdata)
```

Jarvis ouvre les fichiers de l'ordinateur avec ce qui est déjà installé, sans modèle de
vision : mpv.net (audio et vidéo), la visionneuse de Windows (images), pypdf (PDF) et la
bibliothèque standard de Python (Word `.docx`). Code : `tools/fichiers.py`,
`core/fichiers_locaux.py`.

## Ce que tu peux dire

| Tu dis | Outil |
|---|---|
| « joue le fichier réunion de mes téléchargements », « lance la vidéo vacances de mes vidéos » | `jouer_fichier_media` |
| « mets pause », « reprends », « stop », « monte le son », « baisse le volume » | `controler_media` (volume du lecteur, par pas de 10) |
| « ouvre la photo plage de mes images » | `ouvrir_image` (visionneuse de Windows) |
| « ouvre le pdf facture de mes téléchargements » | `ouvrir_document` (affiché + gardé en mémoire) |
| « lis le pdf rapport de mon dossier Cours », puis « lis la suite » | `lire_document` (par tranches d'environ 1 min 30) |
| « résume le document contrat », « résume-le » | `resumer_document` |
| « dans le document, quel est le loyer ? », « et le préavis ? » | `question_document` |

Un chemin complet marche aussi : « lis C:\\Cours\\rapport.pdf ».

## Trouver le fichier

- Dossier cité : Téléchargements, Documents, Bureau, Musique, Vidéos, Images (les vrais
  dossiers de Windows, même déplacés sur OneDrive), ou « mon dossier X » (un dossier de ce
  nom dans Documents, le Bureau, Téléchargements ou le profil).
- Sans dossier : Musique / Vidéos / Images / Documents selon le type, puis Téléchargements
  et le Bureau.
- Le fichier dont le nom contient le plus de mots dits gagne ; à égalité, le plus récent.
  Sans nom : le plus récent. Les sous-dossiers sont fouillés sur 4 niveaux.

## Formats

| Type | Extensions |
|---|---|
| Audio | mp3, wav, flac, m4a, aac, ogg, opus, wma, aiff… |
| Vidéo | mp4, mkv, avi, mov, wmv, webm, m4v, flv, mpg, ts, y4m… |
| Image | jpg, png, gif, bmp, webp, tiff, heic, svg… |
| Documents | PDF texte, Word `.docx`, txt, md, csv, rtf |

**Dit clairement, sans prétendre :** PDF scanné (images, pas de texte : il faudrait une
reconnaissance de texte), PDF protégé par mot de passe, ancien `.doc` (« enregistre-le en
.docx »), `.odt`, tableurs, PowerPoint, fichier introuvable (avec les mots cherchés et les
dossiers fouillés), lecture qui ne démarre pas (erreur de mpv).

## Console

Chaque action y écrit ce qui est réellement ouvert :

```
[lecteur] FICHIER LOCAL (audio) : C:\Users\...\Downloads\reunion equipe.wav
[lecteur] LECTURE EN COURS (verifiee) : reunion equipe.wav
[lecteur] DOCUMENT : C:\Users\...\Cours\rapport de stage.pdf (PDF, 2 pages, 199 caracteres)
[lecteur] DOCUMENT introuvable ou illisible : vieux.doc : l'ancien format Word .doc ...
```

La lecture audio ou vidéo n'est annoncée qu'une fois vérifiée (mpv lit bien ce fichier
et le temps de lecture avance).

## Résumé et questions

Le texte est envoyé au modèle actif (en local : Ollama, avec un contexte de 12 288 jetons,
sinon le texte serait tronqué). Long document : résumé par parties puis résumé global
(`fichiers.morceaux_max` parties au plus). Question : seuls les passages qui partagent des
mots avec la question sont envoyés, et le modèle doit répondre « Le document ne le dit pas
dans les passages que j'ai lus » s'il ne trouve pas. Le dernier document reste le document
courant pendant 30 minutes.

Réglages (`config.yaml`) : `fichiers.contexte`, `fichiers.timeout`,
`fichiers.morceaux_max`, `lecteur.pas_volume`.
