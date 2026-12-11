"""Validate the run settings shared by the web and analysis processes (any prepared catchment)."""

from math import isfinite
import re

PRODUCT = re.compile(r"\d{8}T\d{4}_\d{8}T\d{4}/[a-z0-9_]+-[a-z_]+(?:-[0-9a-f]{6})?(?:-archive-[0-9a-f]{16})?")

DEFAULTS = {"model": "itzi", "source": "synthetic", "intensity": 20.0, "rain_minutes": 30, "dry_minutes": 30,
            "event_start": 0, "event_steps": 3, "infiltration": 0.0, "dtmax": 0.25,
            "event_product": "", "rain_pattern": "", "infiltration_method": "constant"}
LIMITS = {"intensity": (0.1, 150, 0), "rain_minutes": (5, 120, 5), "dry_minutes": (0, 120, 5),
          "event_start": (0, 863, 1), "event_steps": (1, 864, 1), "infiltration": (0, 150, 0),
          "dtmax": (0.1, 1, 0)}
# dtmax: Itzi maximum surface-flow step (s). LISFLOOD-FP was removed on 1 Dec 2026.


def settings(parameters=None):
    if parameters is None:
        parameters = {}
    if not isinstance(parameters, dict) or parameters.keys() - DEFAULTS.keys():
        raise ValueError("Unknown run settings")
    values = DEFAULTS | parameters
    if values["infiltration_method"] not in ("constant", "green_ampt"):
        raise ValueError("Unknown infiltration method")
    if values["infiltration_method"] == "green_ampt" and (values["source"] != "event" or values["infiltration"] != 0):
        raise ValueError("Green-Ampt requires an event product and zero additional hydraulic infiltration")
    if values["model"] != "itzi":
        raise ValueError("Itzi is the only hydraulic model (LISFLOOD-FP was removed on 1 Dec 2026)")
    if values["source"] not in ("synthetic", "radar", "stations", "event"):
        raise ValueError("Select a published rainfall source")
    if values["source"] == "event" and not (isinstance(values["event_product"], str)
                                            and PRODUCT.fullmatch(values["event_product"])):
        raise ValueError("Select a prepared rainfall event product")
    if values["source"] != "event":
        values["event_product"] = ""
    # rain_pattern: "field" (rain per cell) or "catchment_mean" (one rate per interval, same volume).
    values["rain_pattern"] = values["rain_pattern"] or "field"
    if values["rain_pattern"] not in ("field", "catchment_mean"):
        raise ValueError("rain_pattern must be field or catchment_mean")
    if values["rain_pattern"] == "catchment_mean" and values["source"] in ("radar", "stations"):
        raise ValueError("catchment_mean is available for event products and the synthetic pulse")
    for key, (minimum, maximum, step) in LIMITS.items():
        value = values[key]
        if type(value) not in (int, float) or not isfinite(value) or not minimum <= value <= maximum:
            raise ValueError(f"{key} must be between {minimum} and {maximum}")
        if step:
            if value % step:
                raise ValueError(f"{key} must be a multiple of {step}")
            values[key] = int(value)
    if values["source"] != "synthetic" and "infiltration" not in parameters:
        raise ValueError("Set exploratory infiltration explicitly for the observed-rainfall scenario")
    if values["source"] in ("radar", "stations") and values["event_start"] + values["event_steps"] > 72:
        raise ValueError("The run extends past the published event")
    if values["source"] == "synthetic":
        values["infiltration"] = 0.0
    return values


def resolve(parameters, data, case=None):
    if case is None:
        from spec.cases import DEFAULT_CASE
        case = DEFAULT_CASE
    """Check a recipe against the published inputs without queueing it.

    Returns the validated settings, the period, the rainfall volume the model
    receive over the active cells, and the notes that apply to this choice.
    """
    import csv
    import json
    from pathlib import Path
    from spec import cases
    values = settings(parameters)
    where = cases.runnable(data, case)
    case_id, case = case, where.case
    manifest = json.loads((case / "case.json").read_text(encoding="utf-8"))
    area = manifest["active_cells"] * manifest["grid"]["step"] ** 2
    notes = []
    if values["source"] == "synthetic":
        minutes = values["rain_minutes"] + values["dry_minutes"]
        volume = values["intensity"] * values["rain_minutes"] / 60 / 1000 * area
        period = {"clock": "model time", "duration_minutes": minutes}
        notes.append("Uniform pulse on a dry domain: a numerical water-budget control, not an event.")
    else:
        path = (where.events / values["event_product"] / "intervals.csv" if values["source"] == "event"
                else case / "event/intervals.csv" if values["source"] == "radar"
                else where.viewer / "station_inputs/intervals.csv")
        with open(path, newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        chosen = rows[values["event_start"]:values["event_start"] + values["event_steps"]]
        if len(chosen) != values["event_steps"]:
            raise ValueError("The chosen rainfall window is unavailable")
        column = {"radar": "model_m3", "stations": "native_m3", "event": "volume_m3"}[values["source"]]
        volume = sum(float(r[column]) for r in chosen)
        end = chosen[-1]["end_utc"]
        period = {"clock": "UTC", "end_utc": end, "duration_minutes": 5 * len(chosen),
                  "first_interval_end_utc": chosen[0]["end_utc"]}
        notes.append(f"Constant infiltration capacity {values['infiltration']} mm/h on every cell: rain above "
                     "this rate becomes surface water, rain below it is removed without a soil-storage limit. "
                     "Exploratory only; no saturation excess or subsurface flow.")
    if values["infiltration_method"] == "green_ampt":
        product = json.loads((path.parent / "product.json").read_text())
        if (product.get("infiltration") or {}).get("method") == "green_ampt":
            notes = ["Green-Ampt effective rainfall is supplied; no second hydraulic infiltration loss is applied."]
        else:
            if values["rain_pattern"] != "field":
                raise ValueError("Spatial Green-Ampt requires a rainfall field per cell.")
            for source_path in (where.domain / "corine.tif",
                                Path(data) / "static/soils/soil_groups.gpkg",
                                Path(data) / "static/soils/field_capacity_1m.gpkg"):
                if not source_path.is_file():
                    raise ValueError("Spatial infiltration needs prepared land cover, soil groups and field capacity.")
            notes = ["Rainfall shown here is before infiltration. The worker applies spatial Green-Ampt from the first selected interval."]
    notes.append("Itzi receives the rainfall field per 10 m cell." if values["rain_pattern"] == "field" else
                 "Itzi receives the catchment-mean rate per interval (same volume, no spatial pattern).")
    return {"settings": values, "model": values["model"], "case": case_id,
            "station": manifest.get("station_id"), "period": period,
            "active_cells": manifest["active_cells"], "area_km2": area / 1e6,
            "rain_volume_m3": volume, "mean_rain_depth_mm": volume / area * 1000, "notes": notes}
