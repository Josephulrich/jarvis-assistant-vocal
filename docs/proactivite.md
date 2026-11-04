# Briefs proactifs et préparation des réunions

Le planificateur local peut vocaliser un brief à 8 h 30, un bilan à 20 h 30 et
préparer un rendez-vous dans les quinze minutes qui précèdent. Les horaires et
l'avance du rendez-vous sont réglables dans `config.yaml`.

Le brief et le bilan ne sont jamais dits d'eux-mêmes, sauf si tu actives
`brief_matin` ou `brief_soir` : sinon, ils viennent quand tu demandes « fais-moi un
brief », « fais-moi le bilan de ma journée » ou « trie mes mails ». Une fois activés,
ils sont rattrapés jusqu'à deux heures après leur horaire, y compris au lancement.

Tout est désactivé par défaut. Pour l'activer :

```yaml
proactivite:
  actif: true
  brief_matin: false
  heure_matin: "08:30"
  brief_soir: false
  heure_soir: "20:30"
  preparer_reunions: true
  avance_reunion_minutes: 15
  reunions_mails: true
```

Cette configuration active uniquement la préparation des réunions. Pour recevoir
aussi le brief du matin ou le bilan du soir, active les options correspondantes.

La préparation des réunions utilise les événements de l'agenda déjà autorisés
et la boîte IMAP configurée. Quinze minutes avant la réunion, Jarvis lit jusqu'à
trois mails récents associés à l'organisateur, puis résume localement avec Ollama
les échanges et les notes de l'événement. L'annonce vocale est limitée à 65 mots,
soit environ 30 secondes. La lecture utilise le compte défini dans
`mail.adresse` et les paramètres IMAP de `config.yaml` (voir
[docs/mail_triage.md](./mail_triage.md)).
Si le compte configuré est lui-même organisateur, Jarvis recherche les échanges
des participants. Aucun mail n'est envoyé et aucun document n'est ouvert
automatiquement.

Le triage manuel est disponible par « Trie mes mails ». Il lit les dix derniers
mails de la boîte IMAP configurée, puis les classe avec Ollama local ; le contenu
des mails n'est pas envoyé au fournisseur cloud. Le bilan du soir annonce les
événements de demain et les tâches ouvertes.

Les annonces sont mémorisées dans `donnees/proactivite.sqlite` pour éviter les
répétitions après un redémarrage. Le planificateur s'exécute seulement pendant
que Jarvis tourne.

## Rappels et routine

Les rappels marchent même si `proactivite.actif` vaut `false`.

| Tu dis | Ce que fait Jarvis |
|---|---|
| « rappelle-moi demain à 9h de payer le loyer » | rappel unique à cette heure |
| « rappelle-moi dans 20 minutes de sortir le gâteau » | rappel unique, heure calculée |
| « rappelle-moi de poster le courrier » | choisit le prochain moment (9 h, 12 h 30, 15 h, 19 h), au moins une heure plus tard, et le dit |
| « rappelle-moi de prendre mes vitamines tous les jours à 8h » | rappel répété |
| « rappelle-moi de sortir les poubelles chaque mardi soir » | rappel répété sur ces jours |
| « rappelle-moi de m'étirer toutes les 2 heures » | répété entre 9 h et 22 h |
| « quels sont mes rappels ? » | les lit |
| « arrête de me rappeler de boire » | annule le rappel |

Un rappel n'interrompt pas un échange en cours : il est dit juste après. Un rappel
unique manqué (Jarvis éteint) est dit au retour. Un rappel répété manqué depuis plus
de deux heures se tait et attend sa prochaine occurrence.

La routine santé, facultative, se déclare dans `config.yaml` :

```yaml
proactivite:
  routine_sante:
    - {texte: "il est l'heure d'aller dormir", heure: "23:30"}
    - {texte: "boire un verre d'eau", toutes_minutes: 180}
```

Ces rappels sont discrets : ils ne sont dits que si le clavier ou la souris ont servi
dans les quinze dernières minutes, pour ne pas parler dans une pièce vide ni réveiller
quelqu'un. Ils sont posés une seule fois : annulés à la voix, ils ne reviennent pas.
Pour changer une heure, annule le rappel, puis modifie son texte dans `config.yaml`.
Ces rappels sont de simples habitudes, pas des conseils médicaux. Rien ne quitte le PC.
