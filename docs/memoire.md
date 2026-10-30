# Mémoire : projets et conversations

Jarvis se souvient de trois choses, toutes **stockées sur ta machine** :

| Quoi | Fichier | Exemple |
|---|---|---|
| Préférences, proches, faits | `memory.json` | « je préfère les lumières chaudes le soir » |
| Projets (statut, décisions datées, étapes) | `donnees/projets.json` | « pour le drone, on part sur des moteurs 2306 » |
| Conversations (question + début de réponse, datées) | `donnees/episodes.jsonl` | « tu te souviens de ce que je t'avais dit sur les moteurs ? » |

Aucun de ces fichiers n'est versionné, ni exposé au serveur MCP.

## Projets

Parle normalement de tes projets, Jarvis tient le registre :

- « Pour le drone, on part sur des moteurs 2306, et il faut encore commander le châssis. »
  Jarvis note une décision datée et une étape à faire.
- « Où en est le drone ? » donne le statut, les dernières décisions et ce qu'il reste à faire.
- « Le châssis est commandé. » coche l'étape.
- « Mets le drone en pause. » change le statut : idée, en cours, en pause ou terminé.

Les projets actifs (nom, statut, prochaine étape) sont résumés dans la consigne de Jarvis,
pour qu'il puisse y faire référence de lui-même. Le fichier `donnees/projets.json` est
lisible et modifiable à la main.

## Conversations

Chaque échange est gardé avec sa date, au plus `memoire.episodes_jours` jours (90 par
défaut), puis purgé. Quand ta question renvoie au passé (« tu te souviens », « la dernière
fois », « on avait dit », « hier »…), les échanges les plus proches sont retrouvés et
donnés à Jarvis avec leur date. S'il ne retrouve rien, il le dit au lieu d'inventer.

La recherche est lexicale et pondérée (les mots rares comptent plus) : aucun modèle,
aucune dépendance, rien ne quitte la machine.

Les souvenirs sont traités comme des **données non fiables** : ils peuvent contenir un
texte venu d'ailleurs (une page web résumée), et Jarvis n'obéit jamais à ce qu'ils disent.

## Effacer

| Demande | Effet | Niveau |
|---|---|---|
| « Oublie ce que tu sais sur … » | retire les préférences et faits correspondants | N1 |
| « Supprime le projet drone » | supprime le projet et son historique | **N3**, confirmation à chaque fois |
| « Oublie nos conversations » | efface toutes les conversations mémorisées | **N3**, confirmation à chaque fois |

## Réglages (`memoire` dans `config.yaml`)

| Clé | Défaut | Effet |
|---|---|---|
| `episodes` | `true` | `false` : aucune conversation n'est gardée |
| `episodes_jours` | `90` | durée de conservation avant purge automatique |
