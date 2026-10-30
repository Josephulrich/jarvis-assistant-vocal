# Mode concentration

« Jarvis, 45 minutes de concentration » démarre une session locale réversible :

- le HUD passe au rouge ;
- les notifications toast Windows sont désactivées puis restaurées à la fin ;
- Jarvis lance une recherche de musique Lo-Fi seulement si son lecteur est libre ;
- les cycles Pomodoro annoncent les pauses et la fin.

L'activation demande une confirmation. Si une musique joue déjà, elle n'est pas
remplacée et ne sera pas arrêtée à la fin du mode. Le réglage Windows précédent
est conservé dans `donnees/mode_focus.json` pour permettre une restauration au
prochain démarrage si Jarvis est interrompu brutalement.

Cette implémentation neutralise les notifications toast Windows ; elle ne
modifie pas les règles avancées de « Ne pas déranger » ni les exceptions de
contacts prioritaires.
