"""Facultes de Jarvis : facades qui regroupent les outils voisins (voir core/registre.py).

Le modele principal voit « maison », « media », « listes »… au lieu de dizaines
d'outils proches. Chaque operation pointe vers un outil reel ; c'est lui qui est
execute, avec SA confirmation et SON niveau de permission. Un outil absent (module
inactif, dependance manquante) disparait simplement de la facade.
"""
from core.registre import facade

facade("maison", "Pilote la maison : lumieres, ambiances, appareils connectes.", {
    "lumiere": "allumer_lumiere",
    "luminosite": "regler_luminosite",
    "couleur": "changer_couleur",
    "ambiance": "activer_mode",
    "tout_eteindre": "eteindre_tout",
    "lumiere_video": "controler_amaran",
    "appareil": "alexa_appareil",
    "routine_alexa": "alexa_routine",
    "annonce_alexa": "alexa_annoncer",
    "etat_alexa": "alexa_etat",
    "google_etat": "google_home_etat",
    "google_allumer": "google_home_allumer",
    "google_luminosite": "google_home_luminosite",
})

facade("media", "Musique, video et son : jouer, creer ou proposer une playlist, controler, identifier.", {
    "jouer": "lire_musique",
    "arreter": "arreter_musique",
    "en_cours": "musique_en_cours",
    "controle": "controler_media",
    "volume": "regler_volume",
    "spotify_jouer": "lire_spotify",
    "spotify_ouvrir": "lancer_spotify",
    "spotify_controle": "controler_spotify",
    "playlist_ajouter": "ajouter_a_playlist",
    "playlist_creer": "creer_playlist",
    "netflix": "lire_netflix",
    "alexa": "alexa_media",
    "identifier": "identifier_musique",
    "identifier_fichier": "identifier_musique_fichier",
    "derniere_identifiee": "derniere_musique",
})

facade("listes", "Listes (taches, courses) et notes dictees.", {
    "ajouter": "ajouter_tache",
    "afficher": "afficher_taches",
    "terminer": "terminer_tache",
    "enlever": "enlever_element",
    "remettre": "remettre_element",
    "vider": "vider_liste",
    "noter": "noter",
    "lire_notes": "afficher_notes",
    "notes_du_jour": "notes_du_jour",
    "idee_au_hasard": "sortir_idee",
})

facade("applications", "Ouvre les applications, jeux et utilitaires du PC.", {
    "lancer": "launch_app",
    "utilitaire_windows": "ouvrir_application",
    "ajouter": "ajouter_app",
})

facade("projets", "Projets de l'utilisateur : avancement, decisions, etapes.", {
    "noter": "projet_noter",
    "etat": "projet_etat",
    "lister": "projet_lister",
    "etape_faite": "projet_etape_faite",
    "supprimer": "projet_supprimer",
})

facade("focus","Concentration et temps : mode focus, suivi du temps, minuteur.", {
    "demarrer": "demarrer_mode_focus",
    "arreter": "arreter_mode_focus",
    "suivi_demarrer": "demarrer_suivi_temps",
    "suivi_terminer": "terminer_suivi_temps",
    "suivi_exporter": "exporter_suivi_temps",
    "minuteur": "lancer_minuteur",
})
