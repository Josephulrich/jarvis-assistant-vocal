# Atelier : Jarvis écrit et exécute du code, isolé

« Jarvis, simule la chute d'un objet de 2 kg avec frottements et trace la vitesse. »

Jarvis écrit le script Python, l'exécute dans un **conteneur Docker isolé**, lit la sortie
et les erreurs, corrige si besoin, puis te donne le résultat. Les graphiques produits
s'ouvrent dans la visionneuse.

C'est aussi sa méthode par défaut : quand une tâche utile n'a pas d'outil dédié, Jarvis
écrit le script au lieu de répondre qu'il ne sait pas faire (une date, une conversion, un
QR code, un fichier Excel, Word ou PDF). Le résultat vient de ce que le script a imprimé.

Bibliothèques préinstallées : numpy, scipy, sympy, pandas, matplotlib, pint, pillow,
openpyxl, python-docx, reportlab, qrcode.

**Limites :** le conteneur n'a ni internet, ni accès à tes fichiers. Les fichiers produits
restent dans `donnees/atelier/<id>/`, et seuls les 20 derniers dossiers sont gardés.

## Installation (une fois)

1. Lance Docker Desktop.
2. Construis l'image :

   ```powershell
   docker build -t jarvis-atelier docker/atelier
   ```

3. Vérifie : « Jarvis, simule un pendule de 1 m et donne sa période. »

Si Docker Desktop est fermé, Jarvis le démarre. Sans Docker, l'atelier répond qu'il est
indisponible. Il ne retombe **jamais** sur une exécution directe sur ton PC.

## Isolement

Chaque exécution tourne dans un conteneur jetable :

| Protection | Réglage |
|---|---|
| aucun réseau | `--network none` |
| système de fichiers en lecture seule, sauf un `/tmp` jetable | `--read-only` |
| aucun privilège, aucune élévation | `--cap-drop ALL`, `no-new-privileges` |
| ressources bornées | mémoire `atelier.memoire`, processeurs `atelier.cpus`, 128 processus |
| durée bornée | `atelier.delai` secondes, puis le conteneur est tué |
| seul fichier visible | un dossier de travail neuf, `donnees/atelier/<id>/` |

C'est pourquoi l'atelier est **N1** : exécuter le code ne peut rien abîmer sur la machine.
Les 20 derniers dossiers de travail sont gardés pour consulter les résultats, les plus
anciens sont supprimés.

## Atelier ou script sur le PC ?

| Besoin | Outil | Niveau |
|---|---|---|
| calcul, simulation, données, graphique | `atelier_python` (isolé) | N1 |
| agir sur le PC : fichiers, dossiers, applications | `executer_script_python` | N2, confirmation |
| simple calcul chiffré | `calculer` | N1 |

## Réglages (`atelier` dans `config.yaml`)

| Clé | Défaut | Effet |
|---|---|---|
| `image` | `jarvis-atelier` | image Docker utilisée |
| `delai` | `60` | durée maximale d'une exécution (5 à 600 s) |
| `memoire` | `1g` | mémoire maximale du conteneur |
| `cpus` | `2` | processeurs maximum |
| `ouvrir_graphiques` | `true` | ouvre le premier graphique produit |
