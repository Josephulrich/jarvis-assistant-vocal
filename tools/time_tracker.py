"""Outils vocaux de suivi des heures facturables."""
from core.registre import outil
from core.suivi_temps import demarrer, exporter_csv, terminer


@outil(
    nom="demarrer_suivi_temps",
    description="Commence à suivre le temps de travail pour un client. Pour 'je bosse "
                "pour le client X' ou 'démarre le chrono pour X'. Un seul client actif.",
    parametres={
        "type": "object",
        "properties": {"client": {"type": "string", "description": "Nom du client ou projet."}},
        "required": ["client"],
    },
)
def demarrer_suivi_temps(client: str) -> str:
    try:
        resultat = demarrer(client)
    except ValueError as erreur:
        return str(erreur)
    if resultat["deja_active"]:
        return (f"Le suivi est déjà actif pour {resultat['client']} depuis "
                f"{resultat['debut']}. Termine cette session avant d'en commencer une autre.")
    return f"Le suivi de {resultat['client']} commence maintenant."


@outil(
    nom="terminer_suivi_temps",
    description="Termine le suivi du client en cours et exporte les heures enregistrées "
                "dans un CSV local. Pour 'j'ai fini pour X', 'arrête mon chrono'.",
    parametres={"type": "object", "properties": {}},
)
def terminer_suivi_temps() -> str:
    resultat = terminer()
    if resultat is None:
        return "Aucun suivi de temps n'est actif."
    chemin, nombre = exporter_csv()
    minutes = resultat["secondes"] / 60
    return (f"Session terminée pour {resultat['client']} : {minutes:.1f} minutes. "
            f"Le CSV de {nombre} sessions est à jour : {chemin}.")


@outil(
    nom="exporter_suivi_temps",
    description="Réexporte les heures terminées dans le CSV local. Pour 'exporte mes heures "
                "facturables' ou 'mets à jour le CSV'.",
    parametres={"type": "object", "properties": {}},
)
def exporter_suivi_temps() -> str:
    chemin, nombre = exporter_csv()
    return f"CSV mis à jour avec {nombre} sessions : {chemin}."
