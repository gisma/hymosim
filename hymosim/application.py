"""Small application context: regional choices without importing regional code."""
from __future__ import annotations
import json
from math import isfinite
import os
from pathlib import Path
import re

FIELDS = {"schema_version", "id", "title", "default_case", "forecast_cases",
          "bbox_wgs84", "standard_day", "network_workbook", "station_map_source",
          "uplink_source", "static_source_map", "manual_directory", "weather_domains"}
CASE = re.compile(r"station_[A-Za-z0-9_-]{1,40}")


def load(path=None):
    selected = path if path is not None else os.environ.get("HYMOSIM_APPLICATION")
    if not selected:
        return {"schema_version": 1, "id": "generic", "title": "HyMoSim",
                "default_case": "station_demo", "forecast_cases": []}
    path = Path(selected).expanduser().resolve()
    if path.stat().st_size > 65536:
        raise ValueError("Application definition is too large")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or set(value) - FIELDS or value.get("schema_version") != 1:
        raise ValueError("Unsupported application definition")
    if (not isinstance(value.get("id"), str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", value["id"])
            or not isinstance(value.get("title"), str) or not 1 <= len(value["title"]) <= 120):
        raise ValueError("Invalid application identity")
    if not isinstance(value.get("default_case"), str) or not CASE.fullmatch(value["default_case"]):
        raise ValueError("Invalid application default case")
    cases = value.get("forecast_cases", [])
    if (not isinstance(cases, list) or len(cases) > 200
            or any(not isinstance(case, str) or not CASE.fullmatch(case) for case in cases)
            or len(cases) != len(set(cases))):
        raise ValueError("Invalid application forecast selection")
    bbox = value.get("bbox_wgs84")
    if bbox is not None and (not isinstance(bbox, list) or len(bbox) != 4
            or any(type(x) not in (int, float) or not isfinite(x) for x in bbox)
            or not -180 <= bbox[0] < bbox[2] <= 180 or not -90 <= bbox[1] < bbox[3] <= 90):
        raise ValueError("Invalid WGS84 application extent")
    for key in ("standard_day", "network_workbook", "station_map_source", "uplink_source", "manual_directory"):
        if key in value and (not isinstance(value[key], str) or not value[key] or "\x00" in value[key]):
            raise ValueError("Invalid application source reference")
    mapping = value.get("static_source_map", {})
    if not isinstance(mapping, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k,v in mapping.items()):
        raise ValueError("Invalid static source mapping")
    domains = value.get("weather_domains", [])
    fields = {"id", "name", "geometry", "layer", "id_field", "identifier"}
    if not isinstance(domains, list) or len(domains) > 200:
        raise ValueError("Invalid weather domain selection")
    for domain in domains:
        if (not isinstance(domain, dict) or set(domain) != fields
                or any(not isinstance(item, str) or not item for item in domain.values())
                or Path(domain["geometry"]).is_absolute() or ".." in Path(domain["geometry"]).parts):
            raise ValueError("Invalid weather domain reference")
    return value


def reference_day():
    value = load()
    name = value.get("standard_day")
    if not name:
        return None
    path = Path(os.environ["HYMOSIM_APPLICATION"]).expanduser().resolve().parent / name
    return json.loads(path.read_text(encoding="utf-8"))


def data_root():
    return Path(os.environ.get("HYMOSIM_DATA", os.environ.get("BURGWALDHYDRO_DATA",
                Path.home() / ".local/share/hymosim/data"))).expanduser()


def manual_directory():
    value = load()
    name = value.get("manual_directory")
    if name:
        return (Path(os.environ["HYMOSIM_APPLICATION"]).expanduser().resolve().parent / name).resolve()
    return Path(__file__).resolve().parents[1] / "docs/manual/output"
