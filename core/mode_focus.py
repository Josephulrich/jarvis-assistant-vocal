"""Session de concentration locale, réversible et restaurée à la sortie."""
from __future__ import annotations

import atexit
import json
import logging
import os
import threading
import time
from pathlib import Path

from core.config import reglage

LOG = logging.getLogger("jarvis.mode_focus")
_ETAT = Path(__file__).resolve().parent.parent / "donnees" / "mode_focus.json"
_REGISTRE = r"Software\Microsoft\Windows\CurrentVersion\Notifications\Settings"
_VALEUR_TOASTS = "NOC_GLOBAL_SETTING_TOASTS_ENABLED"
_VERROU = threading.RLock()
_SESSION = None


def _winreg():
    if os.name != "nt":
        raise RuntimeError("Le mode concentration Windows est disponible uniquement sous Windows.")
    import winreg
    return winreg


def _ouvrir_registre():
    registre = _winreg()
    acces = registre.KEY_QUERY_VALUE | registre.KEY_SET_VALUE
    return registre, registre.OpenKey(registre.HKEY_CURRENT_USER, _REGISTRE, 0, acces)


def _notifications_actuelles():
    registre, cle = _ouvrir_registre()
    try:
        try:
            return int(registre.QueryValueEx(cle, _VALEUR_TOASTS)[0])
        except FileNotFoundError:
            return None
    finally:
        registre.CloseKey(cle)


def _definir_notifications(valeur):
    registre, cle = _ouvrir_registre()
    try:
        if valeur is None:
            try:
                registre.DeleteValue(cle, _VALEUR_TOASTS)
            except FileNotFoundError:
                pass
        else:
            registre.SetValueEx(cle, _VALEUR_TOASTS, 0, registre.REG_DWORD, int(valeur))
            lu, _type = registre.QueryValueEx(cle, _VALEUR_TOASTS)
            if int(lu) != int(valeur):
                raise OSError("Windows n'a pas confirmé le réglage des notifications.")
    finally:
        registre.CloseKey(cle)


def _sauver_etat(valeur_precedente):
    _ETAT.parent.mkdir(parents=True, exist_ok=True)
    temporaire = _ETAT.with_suffix(".json.tmp")
    temporaire.write_text(json.dumps({"notifications": valeur_precedente}), encoding="utf-8")
    temporaire.replace(_ETAT)


def retablir_si_necessaire():
    """Restaure le réglage Windows laissé par une interruption brutale précédente."""
    if not _ETAT.exists():
        return False
    try:
        donnees = json.loads(_ETAT.read_text(encoding="utf-8"))
        valeur = donnees.get("notifications")
        if valeur is not None:
            valeur = int(valeur)
        _definir_notifications(valeur)
        _ETAT.unlink()
        return True
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        LOG.exception("Impossible de restaurer les notifications de Windows")
        return False


def _notifier_hud(actif):
    try:
        import hud
        hud.focus(actif)
    except Exception:
        LOG.exception("HUD : changement d'état du mode concentration")


def _parler(texte):
    from core import voix
    voix.parler(texte)


def _planifier_phase(duree, phase):
    global _SESSION
    minuterie = threading.Timer(duree, _fin_phase, args=(phase,))
    minuterie.daemon = True
    _SESSION["minuterie"] = minuterie
    minuterie.start()


def _duree_phase(cle, defaut):
    try:
        valeur = int(reglage(cle, defaut))
    except (TypeError, ValueError):
        LOG.error("Durée Pomodoro invalide dans %s", cle)
        valeur = defaut
    return max(1, min(valeur, 60)) * 60


def _fin_phase(phase):
    with _VERROU:
        if not _SESSION:
            return
        restant = _SESSION["fin"] - time.monotonic()
        if restant <= 0:
            terminer(annonce=True)
            return
        if phase == "concentration":
            pause = _duree_phase("focus.pause_minutes", 5)
            prochain = min(pause, restant)
            annonce = f"Pomodoro terminé. Prends {pause // 60} minutes de pause."
            _planifier_phase(prochain, "pause")
        else:
            prochain = min(_duree_phase("focus.pomodoro_minutes", 25), restant)
            annonce = "Pause terminée. Reprends ta concentration."
            _planifier_phase(prochain, "concentration")
    try:
        _parler(annonce)
    except Exception:
        LOG.exception("Annonce de phase Pomodoro indisponible")


def demarrer(duree_minutes: int):
    """Lance une session avec notifications toast coupées puis restaurées à la fin."""
    global _SESSION
    if not 1 <= int(duree_minutes) <= 240:
        raise ValueError("La durée doit être comprise entre 1 et 240 minutes.")
    with _VERROU:
        if _SESSION:
            return False, "Un mode concentration est déjà actif."
        if _ETAT.exists() and not retablir_si_necessaire():
            raise RuntimeError(
                "La session précédente n'a pas pu restaurer les notifications Windows.")
        precedent = _notifications_actuelles()
        _sauver_etat(precedent)
        try:
            _definir_notifications(0)
        except Exception:
            try:
                _definir_notifications(precedent)
                _ETAT.unlink(missing_ok=True)
            except Exception:
                LOG.exception("Restauration après échec d'activation du mode concentration")
            raise

        _SESSION = {
            "fin": time.monotonic() + int(duree_minutes) * 60,
            "notifications": precedent,
            "minuterie": None,
            "musique_demarre": False,
        }
        musique_existante = False
        musique_ok = False
        try:
            from tools import lecteur
            if lecteur.etat():
                musique_existante = True
            else:
                resultat_musique = lecteur.lire_musique("lofi hip hop")
                musique_ok = not resultat_musique.lower().startswith(
                    ("je ne peux pas", "je n'ai pas", "je n'arrive pas"))
                _SESSION["musique_demarre"] = musique_ok
        except Exception:
            LOG.exception("Musique de concentration indisponible")
            musique_ok = False
        _notifier_hud(True)
        _planifier_phase(
            min(int(duree_minutes) * 60, _duree_phase("focus.pomodoro_minutes", 25)),
            "concentration")

    message = f"Mode concentration activé pour {int(duree_minutes)} minutes."
    if musique_existante:
        message += " Une musique était déjà active ; je l'ai laissée intacte."
    elif not musique_ok:
        message += " Je n'ai pas réussi à lancer la musique Lo-Fi."
    return True, message


def terminer(annonce=False) -> str:
    global _SESSION
    with _VERROU:
        if not _SESSION:
            return "Aucun mode concentration n'est actif."
        minuterie = _SESSION.get("minuterie")
        if minuterie:
            minuterie.cancel()
        precedent = _SESSION["notifications"]
        musique_demarre = _SESSION["musique_demarre"]
        erreurs = []
        try:
            _definir_notifications(precedent)
            _ETAT.unlink(missing_ok=True)
        except Exception as erreur:
            LOG.exception("Restauration des notifications Windows")
            erreurs.append(f"les notifications Windows n'ont pas été restaurées ({erreur})")
        _SESSION = None
        _notifier_hud(False)
        if musique_demarre:
            try:
                from tools.lecteur import arreter_musique
                arreter_musique()
            except Exception as erreur:
                LOG.exception("Arrêt de la musique de concentration")
                erreurs.append(f"la musique n'a pas pu être arrêtée ({erreur})")
    if erreurs:
        return "Mode concentration terminé, mais " + " et ".join(erreurs) + "."
    if annonce:
        try:
            _parler("Ta session de concentration est terminée.")
        except Exception:
            LOG.exception("Annonce de fin du mode concentration indisponible")
    return "Mode concentration terminé. Les notifications ont été restaurées."


atexit.register(lambda: terminer())
