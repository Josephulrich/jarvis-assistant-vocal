# Assistant du quotidien : cuisine, courses, shopping, lieux

Mode conseil chaleureux, appuyé sur la **recherche web** (DuckDuckGo via `ddgs`, aucun
scraping de site marchand). Code : `tools/quotidien.py`, `core/quotidien.py`,
`web/hud_quotidien.html`.

## Localisation courante (jamais de ville par défaut)

- « je suis à Lyon maintenant », « je suis arrivé à Bordeaux, cherche dans un rayon de
  5 km », « cherche dans toute la ville » → `definir_localisation`. Une nouvelle ville efface
  l'ancien rayon.
- « où suis-je pour toi ? » → `ma_localisation`.
- Stockée dans `donnees/quotidien.json` (jamais versionné).
- **Avant de supposer, Jarvis demande :**
  - aucune localisation → « Tu cherches dans quelle ville, et dans quel rayon ? » ;
  - localisation de plus de 3 jours (`quotidien.validite_jours`) → « La dernière fois, tu
    étais à Lyon. Tu y es toujours ? » ;
  - ville connue mais rayon inconnu → « dans ton quartier, toute la ville, ou combien de km ? ».
  La recherche est **mise en attente** ; ta réponse (« Nantes, 3 km », « oui toujours »,
  « dans mon quartier ») la relance.
- Une ville dite dans la demande (« un restaurant à Lille ») vaut pour cette recherche
  seulement.
- Rayon : quartier, ville entière, « X km », « à pied » (≈ 1 km), « en voiture » (≈ 15 km).
  Jarvis ne connaît pas les distances exactes et le dit.

## Ce que tu peux demander

| Domaine | Exemples | Outil |
|---|---|---|
| Cuisine | « qu'est-ce que je cuisine ce soir avec des courgettes et de la feta ? », « une recette de curry rapide » | `proposer_recette` : recettes expliquées ; si ta ville est connue, où trouver les ingrédients (marché, épicerie spécialisée) |
| Courses / shopping | « je cherche un robot pâtissier pas cher », « où acheter des chaussures de trail près de moi », « compare les aspirateurs sans fil » | `chercher_produit` : 2-3 options, rapport qualité-prix, fourchette de prix **indicative** tirée des extraits |
| Lieux | « trouve-moi un bon restaurant japonais », « une pharmacie près de moi », « un café sympa pour travailler » | `chercher_lieu` : adresses quand les extraits les donnent, horaires à vérifier |

## Ton et honnêteté

- Phrases naturelles, sans liste froide : 2-3 options, le pour et le contre, une question
  pour affiner (budget, goût, distance), et c'est toi qui décides.
- À voix haute : les noms, jamais les adresses web. Les **liens cliquables** sont dans la vue
  « Quotidien » du HUD (`http://127.0.0.1:8770/quotidien`, ouverte automatiquement) et dans
  la console.
- Prix : jamais « le prix exact » en temps réel ; fourchette d'après les extraits, à vérifier
  sur le lien. Horaires et stocks : à vérifier.
- Faits uniquement d'après les résultats ; un nom cité que Jarvis ne retrouve dans aucun
  résultat est signalé (« je n'ai pas retrouvé « X » dans les résultats, vérifie »).
- Recherche web impossible → il le dit et ne répond pas au hasard.

**Limite :** la synthèse vient du petit modèle local ; il peut mal lire un extrait (constaté :
une friteuse citée pour un robot pâtissier). Les liens à l'écran servent à vérifier.

Réglages : `quotidien.validite_jours`, `quotidien.afficher_liens`.
