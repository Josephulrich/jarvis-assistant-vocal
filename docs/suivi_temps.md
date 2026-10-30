# Suivi du temps de travail

`demarrer_suivi_temps` ouvre une session pour un client. `terminer_suivi_temps`
la clôt et met à jour `donnees/suivi_temps.csv` ; `exporter_suivi_temps`
réexporte toutes les sessions terminées.

Exemples :

- « Je bosse pour le client Acme »
- « J'ai fini, arrête le suivi »
- « Exporte mes heures facturables »

Une seule session peut être active à la fois. Les données restent dans
`donnees/suivi_temps.sqlite` et le CSV local, tous deux ignorés par Git. Une
session encore active n'est pas comptée dans le CSV tant qu'elle n'est pas
terminée.
