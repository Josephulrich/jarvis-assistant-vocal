"""Calcul exact avec unites (voir core/calcul.py) : le modele ne calcule jamais de tete.

Calcul pur, sans acces aux fichiers ni au reseau : N1, et expose au MCP (Hermes peut
s'en servir pour ses analyses sans risque).
"""
from core.calcul import ErreurCalcul, calculer as _calculer
from core.registre import outil


@outil(
    nom="calculer",
    mcp_expose=True,
    description="Calcule EXACTEMENT une expression, unites comprises (pint). A utiliser "
                "pour TOUT calcul numerique, conversion d'unites ou dimensionnement : ne "
                "calcule jamais de tete. Ecris l'expression avec ses unites, ex. "
                "chute de tension monophasee = 2 x longueur (aller ET retour) x courant x "
                "resistivite / section : '2 * 15 m * 10 A * 0.0175 ohm*mm**2/m / 2.5 mm**2' ; "
                "dis l'hypothese retenue (monophase, cuivre...) dans ta reponse ; "
                "'2000 W / 230 V', '90 km/h' vers 'm/s', '20 % * 150 EUR', 'sqrt(2) "
                "* 230 V' s'ecrit '√2 * 230 V'. Une etape par appel si le calcul est long.",
    parametres={
        "type": "object",
        "properties": {
            "expression": {"type": "string",
                           "description": "Expression avec nombres, unites et + - * / ** ( ) %."},
            "unite": {"type": "string",
                      "description": "Unite voulue pour le resultat (optionnel), ex. 'mm', 'kWh'."},
        },
        "required": ["expression"],
    },
)
def calculer(expression: str, unite: str = "") -> str:
    try:
        r = _calculer(expression, unite)
    except ErreurCalcul as e:
        return f"Calcul impossible : {e} Corrige l'expression et reessaie."
    return (f"Resultat exact : {r['texte']} (expression evaluee : {r['expression']}). "
            "Donne ce resultat tel quel, sans le recalculer.")
