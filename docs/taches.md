# Listes de tâches et notes

Stockage **local** : `donnees/taches.sqlite` (SQLite, jamais versionné), persistant entre
les sessions. Code : `core/taches.py` (base), `tools/taches.py` (outils vocaux),
`tools/notes.py` (noter, idées, pont iPhone).

| Tu dis | Ce que fait Jarvis |
|---|---|
| « ajoute appeler le dentiste à ma liste de tâches » | ajoute à la liste « tâches » |
| « mets du lait sur ma liste de courses » | ajoute à la liste « courses » |
| « rappelle-moi de poster le courrier » | programme un rappel à un moment choisi par Jarvis (voir [docs/proactivite.md](./proactivite.md)) |
| « rappelle-moi demain à 9h de payer le loyer » | programme un rappel à cette heure |
| « note que le code du portail est 1234 » | ajoute une note |
| « note cette idée : … » | ajoute une idée (liste « idées », lue par « sors-moi une idée ») |
| « qu'est-ce que j'ai à faire ? », « ma liste de tâches », « ma liste de courses » | lit la liste numérotée (8 premiers), le reste à l'écran |
| « montre mes notes » | lit les notes les plus récentes |
| « j'ai fini le courrier », « j'ai acheté le pain », « coche la 2 » | coche la tâche |
| « enlève le lait de ma liste de courses », « retire le 3 » | retire (mis de côté) |
| « remets-le », « remets le lait » | récupère l'élément retiré |
| « vide ma liste de courses », « efface les tâches terminées » | avec **confirmation** |

- Quelques mots suffisent pour cocher ou retirer (pluriels et conjugaisons tolérés). Si
  plusieurs éléments correspondent, Jarvis les liste et demande « lequel ? » (« le deuxième »).
- « j'ai fini le film », « enlève le son », « remets la musique » ne touchent pas aux listes :
  Jarvis ne coche ou ne retire que ce qui existe dans tes listes.
- Rien n'est effacé pour de bon : un élément retiré reste dans la base (récupérable).
- Les notes envoyées depuis l'iPhone (pont iPhone) et les idées du suivi de contenus vont
  dans la même base.
