# Briefs proactifs et préparation des réunions

Le planificateur local peut vocaliser un brief à 8 h 30, un bilan à 20 h 30 et
préparer un rendez-vous dans les quinze minutes qui précèdent. Les horaires et
l'avance du rendez-vous sont réglables dans `config.yaml`.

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
