"""Read runtime controls when a new solver process starts; never alter a live one."""

import json
import os
from pathlib import Path


def available_threads():
    return len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count() or 1


def validate_threads(value):
    if type(value) is not int or not 1 <= value <= available_threads():
        raise ValueError(f"Itzi threads must be between 1 and {available_threads()}.")
    return value


def solver_threads(data, environment):
    path = Path(data) / "operations/forecast.json"
    config = json.loads(path.read_text()) if path.is_file() else {}
    if "itzi_threads" in config:
        return validate_threads(config["itzi_threads"])
    return validate_threads(int(environment.get("OMP_NUM_THREADS", min(4, available_threads()))))
