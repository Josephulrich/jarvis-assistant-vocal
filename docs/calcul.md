# Calcul d'ingénieur exact

Un modèle de langage se trompe en arithmétique. Jarvis **ne calcule donc jamais de
tête** : le modèle écrit l'expression avec ses unités, l'outil `calculer` la résout
exactement avec [pint](https://pint.readthedocs.io), et le modèle formule la réponse.

| Question | Expression écrite par le modèle | Résultat |
|---|---|---|
| Chute de tension, 10 A sur 15 m en 2,5 mm² de cuivre | `2 * 15 m * 10 A * 0.0175 ohm*mm**2/m / 2.5 mm**2` | 2,1 V |
| Courant d'un radiateur de 2 kW | `2000 W / 230 V` | 8,696 A |
| Énergie d'une voiture de 1 200 kg à 100 km/h | `0.5 * 1200 kg * (27.8 m/s)**2` | 463,7 kJ |
| 3 pouces en millimètres | `3 inch` → `mm` | 76,2 mm |

## Ce qui est accepté

- la notation française : virgule décimale, `×`, `÷`, `²`, `³`, `√`, `Ω`, `°C`, `%`, `€` ;
- toutes les unités usuelles (SI, impériales, préfixes) et leurs conversions ;
- une unité cible facultative (`kWh`, `mm`, `m/s`) ;
- résultat à 4 chiffres significatifs, unités composées simplifiées (W/V devient A).

Une incohérence (des mètres plus des secondes, des euros plus des dollars) est
**signalée**, jamais inventée.

## Limite à connaître

Le calcul est exact, mais **le choix de la formule** reste celui du modèle. Exemple : en
monophasé, la chute de tension compte l'aller *et* le retour du courant. La description
de l'outil le rappelle, et Jarvis doit énoncer l'hypothèse retenue. Un petit modèle local
peut aussi ajouter un commentaire faux autour d'un résultat juste : en mode qualité, c'est
plus rare.

## Sécurité

Calcul pur, sans accès aux fichiers ni au réseau : N1, exposé au MCP. L'expression
n'est jamais évaluée par Python : pint utilise son propre interpréteur, et un filtre en
amont n'accepte que des nombres, des unités et des opérateurs, avec une longueur bornée
et des exposants bornés (`10**10**10` est refusé).
