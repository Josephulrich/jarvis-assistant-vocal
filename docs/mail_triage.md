# Triage local des mails et réponses en brouillon

Jarvis peut classer les dix derniers courriels accessibles en IMAP à l'aide d'Ollama, sans
envoyer leur contenu à un fournisseur cloud. Le triage est en lecture seule :
les messages sont récupérés en IMAP readonly sans les marquer comme lus, et les
pièces jointes ne sont pas téléchargées.

## Utilisation

- « Trie mes mails » classe les dix derniers messages par urgence et distingue
  les newsletters et les messages de clients mécontents.
- « Fais-moi un récap de mes mails d'aujourd'hui » filtre les messages reçus
  depuis minuit selon la date du serveur IMAP, puis les classe localement.
- « Réponds au mail numéro 2 que je valide le devis » prépare et lit un
  brouillon, sans l'envoyer.
- L'envoi demeure une action séparée et exige la confirmation explicite existante.

Le classement est une aide : vérifie les résumés et l'urgence avant de décider
quoi que ce soit. Le texte des courriels est traité comme une donnée non fiable,
jamais comme une instruction à exécuter.

## Activation

Le triage manuel nécessite une messagerie IMAP configurée, Ollama démarré et un
modèle téléchargé. Il utilise `ollama.modele` par défaut. Pour sélectionner un
autre modèle, renseigne `mail.triage_modele`. Les résultats sont demandés selon
un schéma JSON strict ; si un lot est incomplet, Jarvis le reprend mail par mail.
Renseigne ces options dans `config.yaml` :

```yaml
mail:
  adresse: "ton.adresse@gmail.com"
  utilisateur_imap: "ton.adresse@gmail.com"
  mot_de_passe: "secret fourni par ton fournisseur"
  serveur_imap: "imap.gmail.com"
  port_imap: 993
  imap_ssl: true
```

Pour Gmail, le mot de passe habituel du compte est généralement refusé par
IMAP : il faut un mot de passe d'application Google (16 caractères), disponible
si la validation en deux étapes est activée. Tu peux conserver l'ancien champ
`mot_de_passe_app` ; Jarvis l'utilise comme solution de repli si `mot_de_passe`
est vide. Pour OVH et d'autres fournisseurs, indique le serveur IMAP et le mot
de passe fournis par le fournisseur. Outlook/Microsoft peut imposer OAuth2 ;
la connexion IMAP par mot de passe n'est alors pas suffisante.

Le tri et les résumés sont traités par le modèle Ollama local configuré dans
Jarvis ; il n'est pas nécessaire d'installer séparément la bibliothèque Python
`ollama`. Ne mets pas de vrais identifiants dans un dépôt partagé.

L'envoi et le déplacement vers la corbeille restent des actions Gmail OAuth
séparées. Ils nécessitent toujours leurs autorisations OAuth et la confirmation
existante pour toute action réelle. La lecture IMAP fonctionne indépendamment
de cette configuration OAuth.

Le résultat commence par une synthèse des priorités et des catégories, puis
présente les messages en listes courtes, du plus urgent au moins urgent. Chaque
paraphrase est limitée à 14 mots et le numéro du mail est conservé pour permettre
une réponse ciblée. Les catégories peuvent recouper les niveaux d'urgence.

Le triage automatique du brief de démarrage est désactivé par défaut. Pour
l'activer explicitement dans le `config.yaml` local :

```yaml
mail:
  triage_demarrage: true
  triage_modele: ""
```

Le serveur Ollama doit rester sur la machine (`localhost`). Jarvis refuse un
serveur Ollama configuré sur une adresse distante pour ce traitement privé.
