# Parler à Jarvis depuis Telegram

Écris ou envoie un vocal à ton bot depuis ton téléphone, où que tu sois. Jarvis répond depuis ton PC
et t'envoie aussi tes rappels. Il va chercher les messages lui-même : aucun port ouvert, aucun tunnel.

## Installation

1. Dans Telegram, ouvre `@BotFather`, envoie `/newbot`, et récupère le jeton.
2. Ouvre `@userinfobot` et note ton numéro de compte.
3. Ajoute à `config.yaml`, sans jamais partager le jeton :

   ```yaml
   telegram:
     token: "ton jeton"
     utilisateur: 123456789
     rappels: true
   ```

4. Relance Jarvis, ouvre ton bot et appuie sur **Démarrer**.

Si le jeton fuite, envoie `/revoke` à `@BotFather`, puis remplace-le dans `config.yaml`.

## Utilisation

Écris-lui ou envoie un vocal. Un bot ne reçoit pas d'appel téléphonique. À un vocal, Jarvis répond par
écrit et par un vocal (`telegram.reponse_vocale`). Les boutons sous la zone de texte et le menu **/**
donnent tes rappels, tes tâches et deux rendez-vous de savoir :

- **Notion du jour** : un concept d'ingénierie différent chaque jour, tiré de Wikipédia.
- **Veille tech** : des publications récentes de ton domaine, avec leur lien. Règle tes sujets dans
  `telegram.domaines`, en anglais.

## Ce que le bot peut faire

| Permis à distance | Réservé au PC |
|---|---|
| chercher une info, services en ligne, météo, heure, calcul | mails, appels, achats, réservations |
| créer, lire et annuler des rappels | fichiers, scripts, atelier |
| ajouter et lire des tâches | finances, notes, mémoire, agenda |
| | micro, caméra, écran, lumières, maison |

La liste est `OUTILS_DISTANTS` dans `core/telegram_bot.py`. Tout ajout doit rester une action N1 : une
action N2 ou N3 ne peut pas être confirmée à distance.

## Sécurité

- Seul le compte `telegram.utilisateur` est écouté, en conversation privée. Les autres sont ignorés
  sans réponse.
- Un message vieux de plus de 5 minutes n'est pas exécuté : Jarvis te le dit et attend que tu le renvoies.
- Chaque outil est revérifié à l'exécution, même si le modèle en tente un autre.

## Limites

- **Le PC doit être allumé**, avec Jarvis lancé.
- **Telegram peut lire ces messages :** un bot n'est pas chiffré de bout en bout. N'y envoie rien de
  sensible. Tes rappels y passent aussi, sauf si tu mets `telegram.rappels: false`.
- **L'anonymat ne s'applique pas ici :** même avec le curseur sur local, Telegram voit tes messages et
  l'adresse IP du PC.
- **Curseur sur local :** Granite peut mettre une ou deux minutes à répondre.
- **Vocaux :** deux minutes au maximum. Ils sont transcrits par Whisper sur ton PC.
