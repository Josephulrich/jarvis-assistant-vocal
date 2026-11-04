# Google Agenda dans Jarvis

Jarvis peut lire les événements Google Agenda, créer un événement dans
l'agenda principal et supprimer un événement après confirmation.
La création et la suppression demandent toujours une confirmation avant toute
modification. La connexion à Google Agenda est indépendante de la configuration
IMAP des mails.

## Ce qu'il faut préparer

- Un compte Google que tu peux autoriser dans le navigateur.
- Google Calendar API activée dans un projet Google Cloud.
- Un client OAuth de type **Application de bureau**.
- Le fichier OAuth local `google_credentials.json`.

Ne partage pas `google_credentials.json`, `google_token.json` ou leur contenu.
Ils contiennent des données de connexion et restent sur ton ordinateur.

## 1. Créer le projet et activer l'API

1. Connecte-toi à [Google Cloud Console](https://console.cloud.google.com/) avec
   le compte Google que Jarvis utilisera.
2. Crée un projet, ou sélectionne un projet dont tu es propriétaire.
3. Ouvre **API et services → Bibliothèque**, recherche **Google Calendar API**,
   ouvre sa fiche puis clique **Activer**.

## 2. Régler l'écran de consentement OAuth

1. Dans Google Cloud Console, ouvre **Google Auth Platform → Audience**. Si
   l'assistant de configuration apparaît, renseigne le nom de l'application et
   l'adresse de contact demandés.
2. Choisis **Externe** pour autoriser un compte Google personnel.
3. Si l'application reste en mode **Test**, ajoute sous **Utilisateurs test**
   l'adresse Google qui sera sélectionnée lors de l'autorisation.
4. Enregistre.

Si Google impose **Interne** ou affiche `403 org_internal`, le projet dépend
d'une organisation Google Workspace qui interdit les comptes externes. Utilise
alors un projet créé avec un compte Google personnel, active Calendar API dans
ce projet et configure son audience comme **Externe**.

## 3. Créer et installer le client OAuth

1. Ouvre **API et services → Identifiants → Créer des identifiants → ID client
   OAuth**. Selon l'interface, ce menu peut se trouver dans **Google Auth
   Platform → Clients**.
2. Pour le type d'application, sélectionne **Application de bureau**. Ne choisis
   pas « Application Web ».
3. Crée le client, puis télécharge son fichier JSON.
4. Renomme le fichier exactement `google_credentials.json`.
5. Place-le à la **racine du dépôt Jarvis** : le même dossier que `jarvis.py` et
   `pyproject.toml`. Ne le mets ni dans `tools`, ni dans `docs`, ni dans
   `config.yaml`. Le chemin est relatif au dossier du projet ; par exemple, si
   ton dépôt se trouve dans `C:\Users\ton-nom\Documents\Atlas-vocal`, le fichier
   doit être `C:\Users\ton-nom\Documents\Atlas-vocal\google_credentials.json`.

Le dépôt ignore `google_credentials.json` et `google_token.json` avec Git. Le
premier est téléchargé depuis Google ; le second sera généré localement à la
première autorisation.

## 4. Autoriser Jarvis une première fois

Dans VS Code, ouvre un terminal **à la racine du dépôt** (le dossier qui contient
`jarvis.py`), puis exécute :

```powershell
uv run python -m tools.agenda
```

Le navigateur s'ouvre. Sélectionne le même compte Google que celui ajouté aux
utilisateurs test, examine l'autorisation Agenda et accepte-la. Google redirige
ensuite vers Jarvis ; le terminal affiche la liste des agendas accessibles.
Jarvis crée `google_token.json` dans le dépôt. Garde ce fichier privé et ne le
partage pas.

Si le navigateur affiche une page « application non vérifiée » pour ton
application en mode Test, vérifie d'abord que tu utilises le compte ajouté aux
utilisateurs test. N'ignore pas un message `403 org_internal` : corrige
l'audience comme indiqué à l'étape 2.

## 5. Vérifier la configuration et utiliser l'agenda

Par défaut, Jarvis utilise les réglages suivants dans `config.yaml` :

```yaml
agenda:
  credentials: "google_credentials.json"
  token: "google_token.json"
  calendrier_principal: "primary"
  calendriers: []
```

Les chemins sont relatifs à la racine du dépôt. Tu n'as normalement pas besoin
de modifier ces réglages. `calendrier_principal: "primary"` indique que la
création se fait dans l'agenda principal du compte autorisé. `calendriers` sert
à filtrer les agendas consultés ; une liste vide signifie que Jarvis les lit
tous.

Essaie ensuite des demandes comme :

- « J'ai quoi demain ? »
- « Ajoute un rendez-vous chez le dentiste le 28 octobre 2026 à 14h30, durée
  45 minutes. »

Pour une création, Jarvis répète les détails et attend une confirmation. Tu peux
répondre **« oui » ou « non » dans le champ de chat du HUD, ou à voix haute**.
Un « oui » dans le chat est traité directement comme une confirmation ; Jarvis
ne relance pas le modèle pour interpréter ce simple accord.

Après confirmation, vérifie l'événement dans Google Agenda avec le même compte.
Jarvis écrit dans l'agenda principal (`primary`), même si un autre agenda est
sélectionné ou affiché dans Google Agenda.

## Changer de compte ou réparer une autorisation

Si tu as choisi le mauvais compte, changé de projet/client OAuth, ou reçu une
erreur de jeton :

1. Ferme Jarvis.
2. Supprime uniquement le fichier `google_token.json` à la racine du dépôt.
3. Vérifie que le bon `google_credentials.json` est à cet endroit.
4. Relance `uv run python -m tools.agenda` et autorise le bon compte.

Cela ne supprime aucun événement Google Agenda.

## Sécurité du fichier OAuth

Un fichier `google_credentials.json` copié dans un message, une capture ou un
dépôt public doit être considéré comme exposé. Dans Google Cloud Console,
supprime/révoque l'ancien client OAuth, crée-en un nouveau, remplace le fichier
local et supprime `google_token.json` avant de refaire l'autorisation. Ne colle
jamais le nouveau JSON dans un chat et ne l'envoie à personne.

## Deadlines Loopstr (optionnel)

Le suivi Loopstr est indépendant de Google Agenda. Si tu utilises son flux iCal,
configure son URL privée dans `config.yaml` :

```yaml
loopstr:
  url: "https://.../loopstr.ics"
```

Jarvis actualise ce flux avec un cache de 15 minutes et peut ajouter les
échéances de la semaine au brief du matin.

## Si l'accès expire chaque semaine

Tant que l'application Google est en mode **Test**, Google annule l'accès au bout de sept jours. Pour
que cela s'arrête :

1. Ouvre la [Google Auth Platform](https://console.cloud.google.com/auth/audience) de ton projet.
2. Dans **Audience**, clique sur **Publier l'application**, puis confirme. Aucune vérification n'est
   nécessaire pour ton seul usage.
3. Lance, une seule fois, la commande qui renouvelle l'agenda et Gmail :

   ```powershell
   uv run python -m tools.google_auth
   ```

Google affiche « application non validée » : choisis **Paramètres avancés**, puis **Accéder à**. C'est
normal pour une application que tu as créée toi-même.

