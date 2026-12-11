"""Administrator settings for the independent forecast scheduler; no model work."""

import fcntl
import hashlib
import json
from pathlib import Path

from analysis.run_control.operational import DEFAULT_POLICY, configuration, validate_configuration
from spec.job_protocol import store
from analysis.run_control.runtime import available_threads
from spec import cases


def revision(config):
    return hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()


def settings(data):
    config = configuration(data)
    if config is None:
        return {"configured": False}
    status_path = Path(data) / "operations/forecast-status.json"
    status = json.loads(status_path.read_text()) if status_path.is_file() else {}
    retention_path = Path(data) / "operations/retention-status.json"
    retention = json.loads(retention_path.read_text()) if retention_path.is_file() else {}
    registered = cases.register(data) if (Path(data) / cases.DELINEATION).is_file() else []
    return {"configured": True, "revision": revision(config), "enabled": config["enabled"],
            "run_policy": config.get("run_policy", DEFAULT_POLICY), "policy_active": bool(config.get("run_policy")),
            "retention_days": config.get("retention_days", 7), "retention_scope": "automatic",
            "itzi_threads": config.get("itzi_threads", min(4, available_threads())), "available_threads": available_threads(),
            "cases": config["cases"], "prepare_missing": config.get("prepare_missing", False),
            "catchments": [{key: row.get(key) for key in ("case", "station", "watercourse", "status", "area_km2", "review_text")}
                           for row in registered],
            "status": {key: status.get(key) for key in ("state", "last_poll_utc", "last_trigger", "daily_date", "trigger_metrics")},
            "retention": {"checked_utc": retention.get("checked_utc"), "last_moved": len(retention.get("moved", [])),
                          "last_purged": len(retention.get("purged", []))}}


def update(data, body):
    allowed = {"revision", "enabled", "daily_hour", "heavy_check_hours", "threshold_1h_mm", "threshold_6h_mm", "retention_days", "itzi_threads"}
    if not isinstance(body, dict) or not allowed <= set(body) or set(body) - allowed - {"cases", "prepare_missing"}:
        raise ValueError("Submit all forecast settings and their revision.")
    root = Path(data) / "operations"
    if not (root / "forecast.json").is_file():
        raise ValueError("The weather-adapter forecast consumer must be configured first.")
    with (root / "forecast-scheduler.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        current = configuration(data)
        if body["revision"] != revision(current):
            raise ValueError("Forecast settings changed. Reload before saving.")
        policy = {**DEFAULT_POLICY, **(current.get("run_policy") or {}),
                  **{key: body[key] for key in ("daily_hour", "heavy_check_hours", "threshold_1h_mm", "threshold_6h_mm")}}
        replacement = {**current, "enabled": body["enabled"], "run_policy": policy,
                       "retention_days": body["retention_days"], "retention_scope": "automatic", "itzi_threads": body["itzi_threads"]}
        replacement["cases"] = body.get("cases", current["cases"])
        replacement["prepare_missing"] = body.get("prepare_missing", current.get("prepare_missing", False))
        validate_configuration(replacement)
        if replacement["cases"] != current["cases"] or replacement["prepare_missing"]:
            from analysis.run_control.catchment_batch import plan
            selected = plan(data, replacement["cases"])
            if not replacement["prepare_missing"] and any(row["status"] != "ready" for row in selected):
                raise ValueError("Prepare the selected catchments first or enable preparation.")
        store(root / "forecast.json", replacement)
    return settings(data)


def queue_batch(data, body):
    """Deduplicate double clicks while a matching explicit batch is active."""
    from spec.task_protocol import submit_task, tasks
    if set(body) != {"task", "params"} or body.get("task") != "catchment_batch":
        raise ValueError("Invalid catchment batch request.")
    root = Path(data) / "tasks"
    root.mkdir(parents=True, exist_ok=True)
    with (root / "catchment-batch-submit.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for task in tasks(root):
            if task["task"] == "catchment_batch" and task["status"] in ("queued", "running") and task["params"] == body["params"]:
                return task
        return submit_task(root, body)
