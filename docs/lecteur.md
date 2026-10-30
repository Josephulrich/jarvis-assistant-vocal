# Lecteur mpv.net et playlists locales

Le HUD de Jarvis peut gérer des playlists locales pour la musique lue avec
mpv.net. Les playlists **Favoris** et **Travail** existent dès le premier accès ;
tu peux aussi créer des listes comme « Détente », « Sport » ou « Trajet ».

## Utiliser le HUD

- Le lecteur mpv apparaît dans le noyau du HUD uniquement lorsqu'un morceau
  joue dans mpv.net. Il propose lecture/pause, précédent, suivant, arrêt et
  sélection d'une playlist.
- Le bouton **Playlists mpv** dans la barre supérieure ouvre la bibliothèque,
  même lorsqu'aucune musique ne joue.
- Dans la bibliothèque, crée une playlist, ajoute un titre en saisissant son
  titre, artiste ou recherche YouTube, puis utilise **Lire** ou **Retirer** pour
  chaque entrée. Le bouton **＋** du lecteur ajoute le morceau en cours à la
  playlist choisie.
- **Lire** une playlist démarre son premier titre, puis mpv passe au suivant
  lorsque le morceau se termine. Les commandes précédent/suivant parcourent
  aussi la liste. Une playlist personnalisée peut être supprimée ; les listes
  intégrées Favoris et Travail sont protégées.

## Données conservées

Les playlists sont stockées localement dans `logs/mpv/playlists.json`, un
emplacement ignoré par Git. Une entrée ne contient que son identifiant, son
titre et le texte de recherche utilisé pour la retrouver. Aucun son, fichier
téléchargé ou URL de lecture temporaire n'est conservé. Comme la lecture passe
par une recherche YouTube, le résultat correspondant peut varier dans le temps.

La bibliothèque accepte jusqu'à 50 playlists et 1 000 entrées par playlist.
Pour contrôler la musique, Jarvis doit être lancé avec ses dépendances mpv.net
et yt-dlp disponibles.
