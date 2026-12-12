"""Small application context: regional choices without importing regional code."""
from __future__ import annotations
import json
from datetime import datetime, timezone
from math import isfinite
import os
from pathlib import Path
import re

FIELDS = {"schema_version", "id", "title", "default_case", "forecast_cases",
          "bbox_wgs84", "standard_day", "network_workbook", "station_map_source",
          "uplink_source", "static_source_map", "manual_directory", "weather_domains",
          "reference_event", "manual_pdf_basename"}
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
    for key in ("standard_day", "manual_directory"):
        if key in value:
            asset_path(path, value[key])
    basename = value.get("manual_pdf_basename", "burgwaldhydro-manual")
    if not isinstance(basename, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", basename):
        raise ValueError("Invalid application manual PDF basename")
    if "reference_event" in value:
        event_bounds(value["reference_event"])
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


def definition_path(path=None):
    selected = path if path is not None else os.environ.get("HYMOSIM_APPLICATION")
    return Path(selected).expanduser().resolve() if selected else None


def asset_path(definition, name):
    relative = Path(name)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("Application documentation and recipe paths must be relative to the application")
    parent = Path(definition).parent.resolve()
    target = (parent / relative).resolve()
    if not target.is_relative_to(parent):
        raise ValueError("Application resource resolves outside the application")
    return target


def reference_day(path=None):
    value = load(path)
    name = value.get("standard_day")
    if not name:
        return None
    result = json.loads(asset_path(definition_path(path), name).read_text(encoding="utf-8"))
    if not isinstance(result, dict):
        raise ValueError("Application reference recipe must be a JSON object")
    return result


def event_bounds(event, *, legacy_naive_utc=False):
    if not isinstance(event, dict) or set(event) != {"start", "end"}:
        raise ValueError("A reference event requires start and end")
    bounds = []
    for key in ("start", "end"):
        if not isinstance(event[key], str):
            raise ValueError("Reference-event times must be ISO strings")
        value = datetime.fromisoformat(event[key].replace("Z", "+00:00"))
        if value.tzinfo is None:
            if not legacy_naive_utc:
                raise ValueError("Reference-event times require an explicit time zone")
            value = value.replace(tzinfo=timezone.utc)
        value = value.astimezone(timezone.utc)
        if value.minute % 5 or value.second or value.microsecond:
            raise ValueError("Reference-event times must align to five minutes")
        bounds.append(value)
    if bounds[1] <= bounds[0]:
        raise ValueError("Reference-event end must follow start")
    return tuple(bounds)


def reference_event(start=None, end=None, *, path=None):
    """Use explicit bounds or the selected application's event; never a regional fallback."""
    if start is not None or end is not None:
        return event_bounds({"start": start, "end": end})
    value = load(path)
    if "reference_event" in value:
        return event_bounds(value["reference_event"])
    day = reference_day(path)
    if day is not None:
        # Existing regional recipe files used unzoned strings documented as UTC.
        return event_bounds(day.get("event"), legacy_naive_utc=True)
    raise ValueError("Select explicit start/end or an application reference event before preparing a new case")


def data_root():
    return Path(os.environ.get("HYMOSIM_DATA", os.environ.get("BURGWALDHYDRO_DATA",
                Path.home() / ".local/share/hymosim/data"))).expanduser()


def manual_directory(path=None):
    value = load(path)
    name = value.get("manual_directory")
    if name:
        return asset_path(definition_path(path), name)
    return Path(__file__).resolve().parents[1] / "docs/manual/output"


def manual_pdf(language, path=None):
    if language not in ("en", "de"):
        raise ValueError("Unsupported manual language")
    basename = load(path).get("manual_pdf_basename", "burgwaldhydro-manual")
    return manual_directory(path) / f"{basename}.{language}.pdf"
