# Services en ligne

Jarvis consulte des services gratuits sans clé par un seul outil, `interroger_api`, décrit par le
catalogue `core/api_catalogue.py`. Le carnet complet est dans [carnet_api.html](./carnet_api.html).

Exemples : « de quoi parle cet anime ? », « quelle couleur Tempo demain ? », « combien vaut un euro en
dollars ? », « quelle est la qualité de l'air à Lyon ? », « quel est le SIREN de cette société ? ».

## Questions factuelles

Tempo, change, F1, air, pollen, séismes, jours fériés, entreprise, prix d'un jeu et publications passent
par une route fixe (`router_api`). Les données sont lues, puis le modèle les met en français sans
pouvoir ajouter un chiffre.

## Quand un service tombe

Jarvis ne lit jamais d'erreur technique. Il dit ce qui se passe et propose une solution :

> Visiblement, l'API AniList n'est plus valable : son adresse n'existe plus. Je te propose d'essayer
> Kitsu ou Jikan à la place.

Si tous les services essayés échouent, cette phrase est dite telle quelle : le modèle ne peut pas
improviser une réponse. Le détail reste dans `logs/jarvis.log`.

## Ajouter un service

Ajoute une ligne au catalogue, avec un exemple de recherche, puis vérifie-la par un vrai appel :

```powershell
uv run python tests/verifier_api.py
uv run python tests/verifier_api.py --tor
```

Les services à clé ou à compte ne sont pas dans ce catalogue. Une clé irait dans `config.yaml`.

## Sécurité

Lecture seule, sans clé : N1, non exposé au MCP. Tout résultat est traité comme un contenu externe non
fiable. Avec le curseur sur local, voir [anonymat.md](./anonymat.md).
