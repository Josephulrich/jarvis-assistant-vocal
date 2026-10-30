# Couper Jarvis à la voix

Pendant que Jarvis parle, dis **« stop »**, **« attends »** ou **« tais-toi »** : il se tait
tout de suite et t'écoute, sans mot d'activation, pour que tu rediriges la conversation.
« Laisse tomber », « c'est bon » ou « ok merci » le font taire sans relancer l'écoute.
Dire « Hey Jarvis » par-dessus fonctionne toujours aussi.

## Comment ça marche

Le micro entend aussi l'enceinte. Mais Jarvis sait exactement ce qu'il joue : c'est la
référence d'un **annuleur d'écho**, comme en visioconférence (`core/interruption.py`).

1. **Retard enceinte → micro.** Il est estimé une fois par session, sur la première
   seconde et demie de parole, par corrélation des enveloppes à 10 ms.
2. **Annulation d'écho.** Un filtre adaptatif (NLMS partitionné en fréquence, 300 ms de
   réponse : son direct et réverbération de la pièce) apprend comment la voix de Jarvis
   arrive au micro, puis la soustrait. Un changement de volume est compensé bloc par bloc.
3. **Ta voix.** C'est ce qui reste, nettement au-dessus du résidu habituel. Deux blocs de
   80 ms sur trois suffisent : un « stop » court est capté.
4. **Whisper** transcrit ce résidu, sans la voix de Jarvis. La lecture est stricte : la
   phrase doit être courte et ne contenir que des mots d'arrêt. Si Jarvis dit lui-même
   « il y a un panneau stop », rien ne se coupe.

Si la voix Windows (SAPI) est utilisée, aucune référence audio n'est disponible : l'ancien
critère de niveau sert alors de repli.

## Tester

1. Lance `uv run python jarvis.py` avec `interruption.debug: true` dans `config.yaml`.
2. Pose une question à réponse longue (« raconte-moi l'histoire de la tour Eiffel »).
3. Pendant qu'il parle, dis « stop » d'une voix normale.
4. La console affiche :
   - `[interruption] retard enceinte -> micro : … ms` (une fois par session) ;
   - `voix par-dessus Jarvis` ;
   - `entendu par-dessus Jarvis : 'Stop.'` ;
   - `[micro] Je t'ecoute`.
5. Dis ta nouvelle demande, sans « Hey Jarvis ».

Recommence avec « attends », puis « tais-toi », puis laisse-le finir une phrase
contenant « stop » pour vérifier qu'il ne se coupe pas lui-même.

## Réglages (`interruption` dans `config.yaml`)

| Clé | Défaut | Effet |
|---|---|---|
| `rapport_voix` | 6.0 | Baisse-le si ta voix n'est pas détectée ; monte-le en cas de détections parasites. |
| `pic_indice` | 25.0 | Seuil au-delà duquel Whisper reçoit la liste des mots d'arrêt ; monte-le en cas de fausses coupures. |
| `debug` | false | Affiche le retard mesuré, les détections et ce que Whisper entend. |

Limites connues :

- Une enceinte Bluetooth très lente (latence supérieure à 0,8 s) n'est pas gérée.
- Si tu changes d'enceinte en cours de session, relance Jarvis : le retard est mesuré une fois.
- Jarvis réagit environ une seconde après le début du mot : la fin du mot, puis Whisper.
