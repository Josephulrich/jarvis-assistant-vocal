# Diagnostic des systèmes

Demande **« Jarvis, état des systèmes ? »**, « fais un diagnostic » ou « check-up » : la
phrase est reconnue sans passer par le modèle, et Jarvis répond en une ou deux phrases.

> Tous les systèmes sont opérationnels. Réactivité : premier son en 2,1 s en moyenne.
> Coût : 0,12 € aujourd'hui.

En cas de souci, les pannes passent en premier, puis les points d'attention :

> 1 système(s) en panne : le modèle, Ollama ne répond pas : lance « ollama serve ».

Le détail ligne par ligne part dans la console et dans `logs/jarvis.log`.

## Ce qui est vérifié

| Système | Vérification | Attention si… |
|---|---|---|
| modèle | joignable, chargé en mémoire graphique (local) ou clé présente (cloud) | modèle non chargé ; **panne** si injoignable |
| voix | moteur de synthèse actif | repli sur la voix Windows alors qu'un autre moteur est configuré |
| réactivité | médiane du premier son et de la transcription, mesurés pendant la session | premier son > 3 s |
| machine | processeur, mémoire vive, mémoire et température de la carte graphique | RAM ≥ 90 %, VRAM ≥ 97 %, GPU ≥ 85 °C |
| disque | espace libre du disque de Jarvis | moins de 10 Go |
| budget | coût du jour, part du plafond | ≥ 80 % du plafond journalier |
| Hermes | joignable, tâches en cours | **panne** si configuré mais injoignable |
| journal | nombre d'erreurs de la dernière heure | au moins une erreur |

Le contenu du journal n'est jamais lu : seules les erreurs sont comptées.

## Sécurité

Lecture seule (N1). L'outil `etat_systemes` n'est **pas** exposé au MCP : il révèle
l'état interne de la machine. Un contrôle qui plante est marqué « vérification
impossible » sans faire tomber le diagnostic.
