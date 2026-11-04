# Anonymat : utiliser internet avec le cerveau en local

Avec le curseur sur le modèle local, la conversation reste sur le PC. Mais quand Jarvis doit
interroger un service en ligne, il sort forcément du PC. Ce guide explique ce qui est protégé.

## Pourquoi le chiffrement seul ne suffit pas

HTTPS chiffre déjà le trajet. Le service, lui, doit lire ta recherche pour y répondre : on ne peut
pas la lui cacher. Ce qu'il faut protéger, c'est le lien entre la recherche et toi.

| Ce qui peut te trahir | Ce que fait Jarvis |
|---|---|
| Ton adresse IP | Tout passe par Tor, résolution DNS comprise |
| Cookies, clés, comptes | Client neuf à chaque appel, sans cookie, sans clé |
| Empreinte du logiciel | En-têtes génériques, aucune mention de Jarvis |
| Mail, téléphone, IBAN, carte, ton nom | Retirés de la recherche avant l'envoi |
| Ta position exacte | Coordonnées arrondies à environ 1 km |
| Services qui demandent un identifiant | Refusés en local |

Si Tor n'est pas disponible, **rien n'est envoyé** : Jarvis le dit, sans repli sur une connexion
directe. Une recherche qui ne contiendrait que des données personnelles n'est pas envoyée non plus.

## Installation

Une fois, avec Docker Desktop lancé :

```powershell
docker build -t jarvis-tor docker/tor
```

Jarvis lance ensuite le conteneur tout seul. Le port n'est ouvert que sur `127.0.0.1`.

## Réglages (`anonymat` dans `config.yaml`)

| Clé | Défaut | Effet |
|---|---|---|
| `nom` | vide | ton nom de famille, retiré des recherches |
| `toujours` | `false` | utilise Tor aussi avec le cerveau cloud |
| `hote`, `port` | `127.0.0.1`, `9050` | adresse de Tor |

## Limites

- **Ce que tu demandes reste lisible par le service.** Il ne sait pas qui tu es, mais il voit la
  question. Une recherche très personnelle peut t'identifier par son contenu : le filtre ne repère que
  les formats connus, pas une phrase comme « le patient de la chambre 12 ».
- **Tor est plus lent**, et certains services le refusent. Jarvis le dit alors clairement.
- **Couvert :** `interroger_api`, `repondre_api` et `chercher_web`. Les autres outils connectés (météo, Spotify, mail,
  agenda, images) gardent une connexion directe et ne sont pas anonymes.
- Telegram n'est pas anonyme : il lit tes messages et voit l'adresse IP du PC (voir [telegram.md](./telegram.md)).
- La voix ElevenLabs, si elle est choisie, envoie aussi le texte dit à son service.
