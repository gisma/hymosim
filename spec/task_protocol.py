"""Data tasks queued by the web manager and executed by the analysis worker.

A task is a fixed analysis command. Tasks with parameters validate them here
(standard library only, so the web manager needs no NumPy); the analysis code
validates again. The worker runs the commands with BURGWALDHYDRO_DATA set and
stores the combined log beside the task.
"""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import tempfile
from uuid import uuid4

from analysis.data_acquisition.precipitation import shared_weather
from spec import cases
from spec.job_protocol import now, store

STATION_METHODS = {"nearest", "idw", "ordinary_kriging", "ked"}
RADAR_METHODS = {"nearest", "bilinear"}
ICON_METHODS = {"triangle"}
RETRIEVE_JOB = {"stations": "stations", "radar": "radar", "icon_archive": "icon-archive",
                "icon_openmeteo": "open-meteo"}
METHOD_KEYS = {"power", "neighbours", "radius_km", "model"}


def _utc(text):
    value = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    value = value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
    if value.minute % 5 or value.second or value.microsecond:
        raise ValueError("Times must align to five minutes")
    return value


def _build_event(params, data):
    if set(params) - {"start", "end", "source", "method", "parameters", "fetch", "case"}:
        raise ValueError("Unknown event parameters")
    if not {"start", "end", "source", "method"} <= set(params):
        raise ValueError("Event start, end, source and method are required")
    start, end = _utc(params["start"]), _utc(params["end"])
    if not start < end <= start + timedelta(days=3):
        raise ValueError("The event must be longer than 0 and at most three days")
    if end > datetime.now(timezone.utc):
        raise ValueError("The event must lie in the past")
    source, method = params["source"], params["method"]
    methods = {"stations": STATION_METHODS, "radar": RADAR_METHODS,
               "icon_archive": ICON_METHODS, "icon_openmeteo": ICON_METHODS}
    if source not in methods or method not in methods[source]:
        raise ValueError("Unknown rainfall source or method")
    extra = params.get("parameters") or {}
    if not isinstance(extra, dict) or set(extra) - METHOD_KEYS:
        raise ValueError("Unknown method parameters")
    case = cases.check_case(params.get("case", cases.DEFAULT_CASE))
    cases.runnable(data, case)
    fetch = params.get("fetch", True)
    if type(fetch) is not bool:
        raise ValueError("fetch must be a boolean")
    if not shared_weather.configured() and (fetch or source == "icon_archive"):
        raise ValueError("Configure MeteoDock for weather acquisition; HyMoSim does not download provider data")
    clean = {"start": start.strftime("%Y-%m-%dT%H:%M"), "end": end.strftime("%Y-%m-%dT%H:%M"),
             "source": source, "method": method, "parameters": extra, "fetch": False,
             "case": case}
    commands = []
    commands.append(["{python}", "-B", "-m", "analysis.data_acquisition.precipitation.event_fields", "build",
                     "--data", "{data}", "--start", clean["start"], "--end", clean["end"], "--source", source,
                     "--method", method, "--params", json.dumps(extra), "--case", case])
    return clean, f"Prepare {source} · {method} · {clean['start']} – {clean['end']} UTC · {case}", commands


def _prepare_catchment(params, data):
    if set(params) - {"station"}:
        raise ValueError("Unknown catchment parameters")
    item = cases.may_prepare(data, str(params.get("station", "")))
    if item["status"] == "ready":
        raise ValueError(f"Station {item['station']} is already prepared")
    return ({"station": item["station"]}, f"Prepare catchment {item['station']} · {item['watercourse']}",
            [["{python}", "-B", "-m", "analysis.run_control.prepare_case", "--data", "{data}",
              "--station", item["station"]]])


def _catchment_batch(params, data):
    from analysis.run_control.catchment_batch import plan
    if set(params) != {"cases", "action"} or params["action"] not in ("prepare", "compute", "prepare_and_compute"):
        raise ValueError("Invalid catchment batch request.")
    selected = [item["case"] for item in plan(data, params["cases"])]
    return ({"cases": selected, "action": params["action"]}, "Prepare or calculate selected catchments",
            [["{python}", "-B", "-m", "analysis.run_control.catchment_batch", "--data", "{data}",
              "--action", params["action"], "--cases", *selected]])


def _sync_icon_archive(params, data):
    """Check the adapter catalogue; never refresh a provider mirror in the core."""
    if params:
        raise ValueError("This task takes no parameters")
    if shared_weather.configured():
        return ({}, "Check the shared weather archive",
                [["{python}", "-B", "-m", "analysis.data_acquisition.precipitation.shared_weather"]])
    raise ValueError("Configure MeteoDock before checking its weather catalogue")


TASKS = {
    "catchment_batch": {"title": "Prepare or calculate selected catchments", "builder": _catchment_batch},
    "operational_forecast": {
        "title": "Run the operational ICON-D2 forecast lane",
        "commands": [["{python}", "-B", "-m", "analysis.run_control.operational", "--data", "{data}", "cycle"]],
    },
    "mikrotik_ingest": {
        "title": "Fetch Mikrotik sensor data",
        "commands": [["{python}", "-B", "analysis/data_acquisition/monitoring_network/mikrotik.py", "ingest"]],
    },
    "derive_stage": {
        "title": "Derive water level per site",
        "commands": [["{python}", "-B", "analysis/data_acquisition/monitoring_network/derive_stage.py", "derive"]],
    },
    "init_assignment": {
        "title": "Export assignments from station registry",
        "commands": [["{python}", "-B", "analysis/data_acquisition/monitoring_network/derive_stage.py", "init"]],
    },
    "build_event": {"title": "Fetch and prepare a rainfall event", "builder": _build_event},
    "prepare_catchment": {"title": "Prepare a catchment for model runs", "builder": _prepare_catchment},
    "sync_icon_archive": {"title": "Check the shared weather archive", "builder": _sync_icon_archive},
}


def submit_task(queue, request):
    if not isinstance(request, dict) or set(request) - {"task", "params"} or request.get("task") not in TASKS:
        raise ValueError("Unknown task")
    if request.get("params") is not None and not isinstance(request["params"], dict):
        raise ValueError("Task params must be an object")
    spec = TASKS[request["task"]]
    if "builder" in spec:
        params, title, commands = spec["builder"](request.get("params") or {}, queue.parent)
    elif request.get("params"):
        raise ValueError("This task takes no parameters")
    else:
        params, title, commands = {}, spec["title"], spec["commands"]
    queue.mkdir(parents=True, exist_ok=True)
    identifier = uuid4().hex
    item = {"id": identifier, "task": request["task"], "title": title, "params": params, "commands": commands,
            "status": "queued", "submitted_at": now(), "updated_at": now()}
    with tempfile.TemporaryDirectory(dir=queue) as name:
        pending = Path(name) / "task"
        pending.mkdir()
        store(pending / "status.json", item)
        pending.rename(queue / identifier)
    return item


def tasks(queue):
    found = []
    for folder in queue.glob("*"):
        if not re.fullmatch(r"[0-9a-f]{32}", folder.name):
            continue
        try:
            record = json.loads((folder / "status.json").read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            continue
        log = folder / "task.log"
        if log.is_file():
            record["log_tail"] = log.read_text(encoding="utf-8", errors="replace")[-2000:]
        found.append(record)
    return sorted(found, key=lambda t: t["submitted_at"], reverse=True)
