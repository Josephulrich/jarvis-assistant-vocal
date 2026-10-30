"""Calibre le mot d'activation sur le PC : score openWakeWord en direct + seuil conseille.

Usage (Jarvis arrete, pour qu'il ne reponde pas pendant la mesure) :
    uv run python scripts/calibrer_reveil.py            # 30 s d'ecoute
    uv run python scripts/calibrer_reveil.py --secondes 45

Dis le mot d'activation 5 a 10 fois, a ta distance habituelle du micro, avec des
pauses, puis parle normalement quelques secondes (pour mesurer les fausses alertes).
Aucun audio n'est enregistre sur le disque. Utilise le meme micro et le meme modele
que Jarvis (config audio.micro, assistant.modele_reveil).
"""
import argparse
import sys
import time
from math import gcd
from pathlib import Path

import numpy as np
import sounddevice as sd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import config, reveil  # noqa: E402

TAUX = 16000
BLOC = 1280          # 80 ms, la trame attendue par openWakeWord
PIC_MIN = 0.05       # en dessous : bruit, pas un essai


def taux_capture(micro):
    force = config.reglage("audio.taux", None)
    if force:
        return int(force)
    try:
        sd.check_input_settings(device=micro, samplerate=TAUX, channels=1, dtype="float32")
        return TAUX
    except Exception:
        info = sd.query_devices(micro, "input")
        return int(round(info.get("default_samplerate") or 48000))


def seuil_conseille(pics, actuel):
    """Seuil sous le plus faible essai reussi, sans descendre trop bas (fausses alertes)."""
    if not pics:
        return None
    faible = min(pics)
    return round(max(0.2, min(actuel, faible * 0.8)), 2)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--secondes", type=float, default=30.0)
    args = parser.parse_args()

    micro = config.reglage("audio.micro", None)
    seuil = float(config.reglage("assistant.seuil_reveil", 0.5))
    phrase = reveil.phrase()
    chemin, _ = reveil.modele_actif()
    detecteur = reveil.charger()
    capture = taux_capture(micro)
    bloc_capture = int(round(BLOC * capture / TAUX))
    nom_micro = sd.query_devices(micro, "input")["name"]

    print(f"Micro    : {nom_micro} ({capture} Hz)")
    print(f"Modele   : {chemin.name}   seuil actuel : {seuil}")
    print(f"\nDis « {phrase} » plusieurs fois pendant {args.secondes:.0f} s...\n")

    pics, pic, dernier_pic, niveau_max = [], 0.0, 0.0, 0.0
    debut = time.monotonic()
    with sd.InputStream(samplerate=capture, channels=1, dtype="float32",
                        device=micro, blocksize=bloc_capture) as flux:
        while time.monotonic() - debut < args.secondes:
            bloc, _ = flux.read(bloc_capture)
            mono = bloc[:, 0]
            if capture != TAUX:
                from scipy.signal import resample_poly
                g = gcd(TAUX, capture)
                mono = resample_poly(mono, TAUX // g, capture // g).astype(np.float32)
            niveau_max = max(niveau_max, float(np.sqrt(np.mean(mono ** 2))))
            score = max(detecteur.predict((mono * 32767).astype(np.int16)).values())
            maintenant = time.monotonic()
            if score > pic:
                pic, dernier_pic = score, maintenant
            # Un essai se termine apres 0,8 s sans nouveau maximum.
            if pic >= PIC_MIN and maintenant - dernier_pic > 0.8:
                pics.append(pic)
                etat = "DETECTE" if pic >= seuil else "rate   "
                print(f"  essai {len(pics):2d} : score {pic:.2f}  {etat}  {'#' * int(pic * 40)}")
                pic = 0.0
    if pic >= PIC_MIN:
        pics.append(pic)

    print(f"\nNiveau micro max : {niveau_max:.3f}"
          + ("   (tres faible : rapproche-toi ou monte le gain du micro dans Windows)"
             if niveau_max < 0.05 else ""))
    if not pics:
        print("Aucun essai capte. Verifie le micro (audio.micro) et parle plus pres.")
        return
    reussis = [p for p in pics if p >= seuil]
    print(f"Essais : {len(pics)}   detectes au seuil {seuil} : {len(reussis)}/{len(pics)}")
    conseil = seuil_conseille([p for p in pics if p >= 0.15], seuil)
    if conseil is not None and conseil < seuil:
        print(f"Seuil conseille : {conseil}  ->  dans config.yaml, assistant.seuil_reveil: {conseil}")
        print("Si Jarvis se reveille ensuite tout seul, remonte-le par pas de 0,05.")
    else:
        print("Le seuil actuel convient.")


if __name__ == "__main__":
    main()
