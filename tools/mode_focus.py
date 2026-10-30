"""Contrôle vocal du mode concentration sous Windows."""
from core.mode_focus import demarrer, terminer
from core.registre import outil


@outil(
    nom="demarrer_mode_focus",
    description="Active un mode concentration Windows réversible pendant une durée : "
                "notifications silencieuses, Lo-Fi, HUD rouge et cycles Pomodoro. "
                "Pour '45 minutes de concentration' ou 'lance mon mode focus'.",
    parametres={
        "type": "object",
        "properties": {"duree_minutes": {
            "type": "integer", "description": "Durée de 1 à 240 minutes."
        }},
        "required": ["duree_minutes"],
    },
    confirmation=True,
    lent=True,
    phrase_attente="Je prépare ton mode concentration.",
)
def demarrer_mode_focus(duree_minutes: int) -> str:
    try:
        _actif, message = demarrer(int(duree_minutes))
        return message
    except (ValueError, RuntimeError, OSError) as erreur:
        return f"Impossible d'activer le mode concentration : {erreur}"


@outil(
    nom="arreter_mode_focus",
    description="Arrête le mode concentration avant la fin et restaure les notifications. "
                "Pour 'arrête mon mode focus' ou 'termine ma session'.",
    parametres={"type": "object", "properties": {}},
)
def arreter_mode_focus() -> str:
    return terminer()
