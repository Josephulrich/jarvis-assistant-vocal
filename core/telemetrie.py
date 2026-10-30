"""Télémétrie matérielle en temps réel (CPU, RAM, GPU0, GPU1).

Récupère l'utilisation du processeur, de la mémoire vive et des processeurs
graphiques NVIDIA (utilisations, mémoire VRAM allouée/totale, température).
Tolérant aux pannes : fallback gracieux si pynvml ou un GPU est indisponible.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List

import psutil

LOG = logging.getLogger(__name__)

# Initialisation paresseuse de NVML (pynvml / nvidia-ml-py)
_NVML_INIT = False
_NVML_OK = False


def _initialiser_nvml() -> bool:
    global _NVML_INIT, _NVML_OK
    if not _NVML_INIT:
        _NVML_INIT = True
        try:
            import pynvml
            pynvml.nvmlInit()
            _NVML_OK = True
        except Exception as e:
            LOG.debug("NVML non disponible ou pas de pilote NVIDIA : %s", e)
            _NVML_OK = False
    return _NVML_OK


# Initialisation d'un premier relevé CPU pour que les appels suivants avec interval=None soient précis et immédiats
try:
    psutil.cpu_percent(interval=None)
except Exception:
    pass


def recuperer_telemetrie() -> Dict[str, Any]:
    """Récupère l'état instantané du CPU, de la RAM et des GPU."""
    # 1. CPU (non bloquant)
    try:
        cpu_pct = float(psutil.cpu_percent(interval=None))
    except Exception:
        cpu_pct = 0.0

    # 2. RAM
    try:
        vm = psutil.virtual_memory()
        ram_data = {
            "used_gb": round(vm.used / (1024 ** 3), 1),
            "total_gb": round(vm.total / (1024 ** 3), 1),
            "percent": round(vm.percent, 1),
        }
    except Exception:
        ram_data = {"used_gb": 0.0, "total_gb": 0.0, "percent": 0.0}

    # 3. GPU (NVIDIA via pynvml / nvidia-ml-py)
    gpus: List[Dict[str, Any]] = []
    if _initialiser_nvml():
        try:
            import pynvml
            count = pynvml.nvmlDeviceGetCount()
            for i in range(min(count, 2)):  # On gère GPU0 et GPU1
                handle = pynvml.nvmlDeviceGetHandleByIndex(i)
                raw_name = pynvml.nvmlDeviceGetName(handle)
                name = raw_name.decode("utf-8") if isinstance(raw_name, bytes) else str(raw_name)
                # Formattage épuré façon HUD Iron Man
                name = name.replace("NVIDIA ", "").replace("GeForce ", "").strip()

                util = pynvml.nvmlDeviceGetUtilizationRates(handle).gpu
                mem = pynvml.nvmlDeviceGetMemoryInfo(handle)
                try:
                    temp = pynvml.nvmlDeviceGetTemperature(handle, pynvml.NVML_TEMPERATURE_GPU)
                except Exception:
                    temp = None

                mem_used_gb = round(mem.used / (1024 ** 3), 1)
                mem_total_gb = round(mem.total / (1024 ** 3), 1)
                mem_pct = round((mem.used / max(1, mem.total)) * 100, 1)

                gpus.append({
                    "index": i,
                    "name": name,
                    "util": int(util),
                    "mem_used_gb": mem_used_gb,
                    "mem_total_gb": mem_total_gb,
                    "mem_percent": mem_pct,
                    "temp": temp,
                })
        except Exception as e:
            LOG.debug("Erreur lecture télémétrie NVML : %s", e)

    return {
        "cpu": {"percent": round(cpu_pct, 1)},
        "ram": ram_data,
        "gpus": gpus,
    }

