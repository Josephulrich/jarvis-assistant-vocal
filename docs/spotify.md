# Spotify — titres, playlists et appareils

Jarvis peut lancer un titre ou une playlist, piloter la lecture, et ajouter une
musique reconnue à une playlist. Tu peux utiliser **plusieurs playlists** :
choisis le nom voulu dans ta demande, il n'y a pas une seule playlist imposée.
Pour Spotify Connect, tu peux aussi associer **un appareil différent à chaque
pièce** (salon, cuisine, etc.).

## Mise en route (une fois)

### 1. Crée une app Spotify
1. Va sur **https://developer.spotify.com/dashboard** → *Create app*.
2. Note le **Client ID** et le **Client secret**.
3. Dans les *Settings* de l'app, ajoute l'**URI de redirection EXACTE** :
   `http://127.0.0.1:8899/callback`

### 2. `config.yaml`
```yaml
spotify:
  client_id: "ton-client-id"
  client_secret: "ton-client-secret"
  playlist: "Jarvis Finds"     # playlist par défaut pour les ajouts sans nom
  auto_ajout: false            # true = ajout AUTO à chaque musique reconnue
  appareils:                   # une entrée par pièce / appareil Spotify Connect
    cuisine: "Jarvis Cuisine"
    salon: "Jarvis Salon"
```

### 3. Connexion
```bash
python scripts/spotify_login.py
```
Ton navigateur s'ouvre → autorise. Le **refresh_token** est sauvé dans
`logs/spotify/token.json` (gitignoré) et réutilisé ensuite. Redémarre Jarvis.

## Utilisation

### Choisir parmi plusieurs playlists

Le réglage `spotify.playlist` définit **une seule playlist par défaut**, utilisée
quand tu demandes un ajout sans préciser de destination. Il ne limite pas les
autres playlists que tu peux utiliser :

- Ajouter la dernière musique reconnue à la playlist par défaut :
  « C'est quoi cette musique ? », puis « Ajoute-la à ma playlist. »
- Choisir une playlist pour cet ajout :
  « Ajoute-la à ma playlist *Jazz du soir*. »
- Ajouter un titre précis à une autre playlist :
  « Ajoute *Blinding Lights* de The Weeknd à ma playlist *Soirée*. »
- Lancer une playlist précise :
  « Lance ma playlist *Chill*. »

Pour **ajouter** un titre à une playlist nommée, celle-ci doit déjà être
accessible dans ton compte Spotify. Jarvis cherche une playlist au nom exact
(sans distinguer majuscules et accents) ; s'il ne la trouve pas, il te le
signale plutôt que de créer une playlist au nom potentiellement mal reconnu.
Pour **lancer** une playlist, Jarvis recherche d'abord une correspondance dans
tes playlists, puis peut chercher dans le catalogue Spotify.
À l'inverse, la playlist **par défaut** `Jarvis Finds` est créée si elle
n'existe pas.

L'option `spotify.auto_ajout: true` ajoute chaque musique reconnue en direct à
la **playlist par défaut**. Elle ne choisit pas une playlist différente par
reconnaissance et ne s'applique pas à l'identification d'un fichier. Laisse-la
à `false` si tu préfères choisir la destination à la voix.

### Créer une playlist complète

Tu peux demander à Jarvis de créer une playlist thématique de zéro et d'y ajouter plusieurs morceaux :
- « Crée-moi une playlist avec 30 openings d'animé. »
- « Crée une playlist *Workout* avec du rock énergique. »

Jarvis conçoit la sélection, recherche les morceaux sur Spotify et les ajoute dans une nouvelle playlist privée sur ton compte.

### Lecteur Spotify dans le HUD

Le HUD affiche le lecteur Spotify au centre de l'interface : pochette, titre,
artiste, progression, lecture/pause, morceau précédent/suivant, volume et
appareil de sortie. Le menu permet de lancer une playlist existante de ton
compte. Utilise l'étoile pour enregistrer une ou plusieurs playlists favorites ;
ce choix est conservé localement dans `logs/spotify/hud.json` et n'est pas
envoyé à Hermes ni exposé au MCP.

Après avoir choisi au moins une favorite, une demande générale comme
« lance de la musique » démarre l'une de ces playlists. Tu peux aussi nommer
une playlist ou un titre dans ta demande. Le HUD actualise le morceau et l'état
de lecture pendant que Jarvis ou l'interface pilote Spotify. Il faut que le
compte Spotify soit connecté et qu'un appareil de lecture soit disponible.

### Choisir l'appareil de lecture

Dans `spotify.appareils`, la clé est le nom de pièce utilisé par Jarvis et la
valeur est le **nom exact de l'appareil Spotify Connect**, tel qu'il apparaît
dans Spotify. Ajoute autant d'entrées que nécessaire :

```yaml
spotify:
  appareils:
    cuisine: "Jarvis Cuisine"
    salon: "Téléviseur du salon"
    bureau: "Enceinte bureau"
```

Le nom de pièce doit correspondre à `piece` pour le satellite concerné dans
`satellites:`. Par exemple, avec `piece: "cuisine"`, les commandes Spotify
prononcées sur ce satellite visent l'appareil associé à `cuisine`. Les commandes
dites depuis le PC utilisent l'appareil Spotify actuellement actif ; elles ne
basculent pas automatiquement vers un satellite configuré.

Pour ajouter un nouvel appareil :

1. Installe ou active Spotify Connect sur l'enceinte, le téléviseur ou le
   satellite, et donne-lui un nom distinctif.
2. Ouvre l'application Spotify officielle et sélectionne cet appareil dans
   **Appareils disponibles** au moins une fois.
3. Ajoute son nom exact sous `spotify.appareils`, avec la pièce correspondante.
4. Redémarre Jarvis, puis essaie depuis cette pièce : « Lance ma playlist *Chill*. »

Si l'appareil n'apparaît pas dans Spotify Connect, Jarvis ne peut pas le
sélectionner. Spotify Premium est requis par les récepteurs librespot/Raspotify.
La lecture locale sur le PC reste disponible sans association à une pièce.

### Commandes de lecture

- Titre : « Joue *Blinding Lights* sur Spotify. »
- Playlist : « Lance ma playlist *Chill* sur Spotify. »
- Contrôles : « Mets en pause », « reprends », « morceau suivant »,
  « morceau précédent ».
- Ajout à la playlist par défaut ou à une playlist nommée : voir les exemples
  ci-dessus.

## Installation d'un récepteur Spotify Connect sur Linux

Un satellite audio peut aussi devenir un récepteur **Spotify Connect**. Installe
un client compatible (par exemple [Raspotify](https://github.com/dtcooper/raspotify)
ou [librespot](https://github.com/librespot-org/librespot)) sur l'appareil de la
pièce, donne-lui un nom distinct, puis associe la pièce à ce nom :

```yaml
spotify:
  appareils:
    cuisine: "Jarvis Cuisine"
    salon: "Jarvis Salon"
```

Une fois l'appareil configuré dans `spotify.appareils`, la `piece` déclarée dans
`satellites[]` est transmise automatiquement aux outils Spotify. Ainsi, « lance
Spotify » ou « lance ma playlist Chill » depuis la cuisine cible son récepteur ;
pause, précédent et suivant restent dans la même pièce.

Après l'installation d'un nouveau récepteur, sélectionne-le une première fois dans
**Appareils disponibles** de l'application Spotify officielle. Spotify Premium est
requis par librespot/Raspotify.

Sur un satellite Linux où Jarvis et Spotify partagent la même enceinte, privilégie
le backend ALSA avec le périphérique `dmix` de la carte. Il conserve l'isolation
systemd de Raspotify tout en permettant le mixage des deux sources :

```bash
sudo install -d -m 755 /etc/systemd/system/raspotify.service.d
sudo systemctl edit raspotify
# Ajouter dans le drop-in :
# [Service]
# Environment="LIBRESPOT_BACKEND=alsa"
# Environment="LIBRESPOT_DEVICE=<PCM_ALSA_PARTAGE>"
# Environment="ALSA_CONFIG_PATH=/etc/asound.conf"
sudo systemctl daemon-reload
sudo systemctl restart raspotify
```

`aplay -l` donne le nom de la carte. Pour une enceinte USB limitée à 48 kHz,
déclare dans `asound.conf` un PCM `plug` au-dessus d'un PCM `dmix` fixé au taux
du périphérique, puis place le nom de ce PCM dans `LIBRESPOT_DEVICE`. `plug`
convertit les 44,1 kHz de Spotify et `dmix` permet aux clients ALSA qui utilisent
ce même PCM de partager la sortie. Une sortie dédiée peut utiliser directement
`plughw:CARD=<NOM_CARTE_ALSA>,DEV=0`, mais elle sera généralement exclusive.
Évite de désactiver
`PrivateUsers` uniquement pour joindre PulseAudio : le backend ALSA est plus
adapté au service système durci fourni par Raspotify.

## Les outils

| Outil | Niveau | MCP | Effet |
|---|---|---|---|
| `ajouter_a_playlist` | N1 | non | ajoute la dernière musique reconnue (ou un titre donné) |
| `lancer_spotify` | N1 | non | ouvre Spotify localement ou reprend dans la pièce du satellite |
| `lire_spotify` | N1 | non | recherche et lance un titre ou une playlist |
| `controler_spotify` | N1 | non | pause/reprend ou change de piste dans une pièce satellite |

## Sécurité / vie privée

- `client_secret` et le **refresh_token** sont des secrets : `config.yaml` et
  `logs/` sont **gitignorés**. Les droits demandés sont limités aux playlists
  (`playlist-read/modify`) et au contrôle Spotify Connect
  (`user-read/modify-playback-state`).
- Si Spotify répond **403**, cela ne prouve pas à lui seul que Premium manque :
  vérifie le compte autorisé, l'abonnement et qu'un appareil Spotify est actif.
  Refais l'autorisation avec `python scripts/spotify_login.py` pour accorder les
  droits de contrôle, puis redémarre Jarvis. Jarvis propose alors mpv.net et
  attend ton « oui » avant de lancer une recherche musicale. Pour une playlist,
  mpv.net cherche un morceau correspondant ; il ne reprend pas la playlist Spotify.
  Les listes personnelles mpv sont gérables depuis la bibliothèque du HUD
  ([guide du lecteur](./lecteur.md)).
- Non exposé au MCP : Hermes/le réseau ne peuvent pas toucher à ta playlist.
- La lecture automatique utilise les permissions Spotify Connect
  `user-read-playback-state` et `user-modify-playback-state`. Elle nécessite un
  compte Premium et un appareil Spotify disponible. En cas de refus, aucune
  lecture mpv.net n'est lancée sans confirmation explicite.
- API **officielle** Spotify (contrairement à Alexa) : stable, ne « casse » pas.
