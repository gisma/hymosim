"""One forecast lane: collect, prepare effective rain, queue Itzi, publish status."""

import argparse
import fcntl
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import shlex
import subprocess
import sys
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from spec import cases
from spec.job_protocol import jobs, store, submit
from spec.task_protocol import submit_task, tasks

DEFAULT_POLICY = {"mode": "daily_and_heavy_rain", "timezone": "Europe/Berlin", "daily_hour": 3,
                  "heavy_check_hours": 3, "lookahead_hours": 24, "threshold_1h_mm": 15.,
                  "threshold_6h_mm": 20., "approval": "provisional_project_group_review"}


def configuration(data):
    path = Path(data) / "operations/forecast.json"
    if not path.is_file():
        return None
    config = json.loads(path.read_text())
    return validate_configuration(config)


def validate_configuration(config):
    if not isinstance(config, dict) or type(config.get("enabled")) is not bool:
        raise ValueError("Invalid forecast configuration.")
    allowed = {"schema_version","enabled","horizon_hours","poll_minutes","cases","scheduler",
               "infiltration_method","initial_moisture","experimental","run_policy","retention_days","retention_scope","itzi_threads","prepare_missing"}
    if set(config) - allowed:
        raise ValueError("Unknown operational setting; provider configuration belongs to the weather adapter.")
    if config.get("schema_version") != 1 or config.get("horizon_hours") != 48:
        raise ValueError("Unsupported operational forecast configuration.")
    selected = config.get("cases")
    if not isinstance(selected, list) or not selected or len(selected) > 200 or not all(isinstance(case, str) for case in selected) or len(set(selected)) != len(selected):
        raise ValueError("Select one or more distinct catchment cases.")
    for case in selected:
        cases.check_case(case)
    if type(config.get("prepare_missing", False)) is not bool:
        raise ValueError("Invalid catchment preparation switch.")
    if not 1 <= config.get("poll_minutes", 30) <= 180:
        raise ValueError("Forecast polling must be between 1 and 180 minutes.")
    if config.get("scheduler", "worker") not in ("worker", "cron"):
        raise ValueError("Unknown forecast scheduler.")
    policy = config.get("run_policy")
    if policy is not None:
        if (not isinstance(policy, dict) or set(policy) != set(DEFAULT_POLICY) or policy["mode"] != "daily_and_heavy_rain"
                or not isinstance(policy["timezone"], str) or policy["approval"] != "provisional_project_group_review"
                or type(policy["daily_hour"]) is not int or not 0 <= policy["daily_hour"] <= 23
                or policy["heavy_check_hours"] not in (3, 6, 12, 24) or policy["lookahead_hours"] != 24
                or any(type(policy[k]) not in (int, float) or not 0 < policy[k] <= 500 for k in ("threshold_1h_mm", "threshold_6h_mm"))):
            raise ValueError("Invalid provisional forecast run policy.")
    if policy is not None:
        try:
            ZoneInfo(policy["timezone"])
        except (ValueError, ZoneInfoNotFoundError) as error:
            raise ValueError("Choose a valid IANA forecast time zone") from error
    if type(config.get("retention_days", 7)) is not int or not 1 <= config.get("retention_days", 7) <= 365:
        raise ValueError("Retention must be between 1 and 365 days.")
    if config.get("retention_scope", "automatic") != "automatic":
        raise ValueError("Unknown retention scope.")
    if "itzi_threads" in config:
        from analysis.run_control.runtime import validate_threads
        validate_threads(config["itzi_threads"])
    return config


def daily_due(policy, previous, moment):
    local = moment.astimezone(ZoneInfo(policy["timezone"]))
    return local.hour >= policy["daily_hour"] and previous.get("daily_date") != local.date().isoformat()


def status_path(data):
    return Path(data) / "operations/forecast-status.json"


def status(data, **values):
    path = status_path(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    current = json.loads(path.read_text()) if path.is_file() else {"schema_version": 1}
    current.update(values, updated_utc=datetime.now(timezone.utc).isoformat())
    store(path, current)


def schedule(data, *, now=None, trigger="worker", force=False):
    """Serialize cron/worker scheduling; use the existing analysis task queue."""
    data = Path(data)
    config = configuration(data)
    if not config or not config.get("enabled") or config.get("scheduler", "worker") != trigger:
        return False
    with (data / "operations/forecast-scheduler.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        if config.get("retention_days"):
            from analysis.run_control.retention import rotate
            rotate(data, config["retention_days"], now=now)
        return _schedule(data, config, now=now, force=force)


def _schedule(data, config, *, now=None, force=False):
    if any(item["task"] == "operational_forecast" and item["status"] in ("queued", "running")
           for item in tasks(data / "tasks")):
        return False
    # Finish a pair of case runs before preparing the next forecast cycle.
    active = [item for item in jobs(data / "jobs") if item.get("operational") and item["status"] in ("queued", "running")]
    if active:
        status(data, state="modelling", active_runs=[item["id"] for item in active])
        return False
    moment = now or datetime.now(timezone.utc)
    path = status_path(data)
    previous = json.loads(path.read_text()) if path.is_file() else {}
    policy = config.get("run_policy")
    if policy and not force:
        local = moment.astimezone(ZoneInfo(policy["timezone"]))
        if not daily_due(policy, previous, moment) and local.hour % policy["heavy_check_hours"]:
            return False
    if previous.get("runs"):
        recorded = {item["id"]:item for item in jobs(data / "jobs")}
        states = [recorded.get(identifier, {}).get("status") for identifier in previous["runs"].values()]
        if states and all(value in ("completed","review") for value in states):
            status(data, state="ready", active_runs=[])
        elif any(value in ("failed","cancelled") for value in states):
            status(data, state="blocked", active_runs=[])
    if not force and previous.get("last_poll_utc") and moment-datetime.fromisoformat(previous["last_poll_utc"]) < timedelta(minutes=config["poll_minutes"]):
        return False
    item = submit_task(data / "tasks", {"task": "operational_forecast"})
    status(data, state="queued", last_poll_utc=moment.isoformat(), task_id=item["id"])
    return True


def cron_entry(data, python=None):
    """No credentials enter crontab; all provider configuration stays in the adapter."""
    data = Path(data).resolve()
    repository = Path(__file__).resolve().parents[2]
    tag = "# burgwaldhydro-forecast-" + hashlib.sha256(str(data).encode()).hexdigest()[:12]
    import os
    application = os.environ.get("HYMOSIM_APPLICATION")
    if application:
        invocation = [python or sys.executable, "-B", "-m", "hymosim", "--application",
                      str(Path(application).resolve()), "forecast", "--data", str(data), "tick"]
    else:
        invocation = [python or sys.executable, "-B", "-m", "analysis.run_control.operational",
                      "--data", str(data), "tick"]
    command = "cd " + shlex.quote(str(repository)) + " && " + shlex.join(invocation)
    command += " >> " + shlex.quote(str(data / "operations/forecast-cron.log")) + " 2>&1"
    return "0 * * * * " + command.replace("%", r"\%") + " " + tag, tag


def install_cron(data):
    """Replace only this instance's entry; preserve every unrelated cron job."""
    data = Path(data).resolve()
    config = configuration(data)
    if not config or not config.get("enabled"):
        raise ValueError("Configure and enable the forecast adapter first.")
    entry, tag = cron_entry(data)
    existing = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
    if existing.returncode and "no crontab" not in existing.stderr.lower():
        raise RuntimeError(existing.stderr.strip())
    lines = [line for line in existing.stdout.splitlines() if not line.endswith(tag)]
    updated = "\n".join(lines + [entry]) + "\n"
    subprocess.run(["crontab", "-"], input=updated, text=True, check=True)
    store(data / "operations/forecast.json", {**config, "scheduler":"cron", "poll_minutes":60})
    return entry


def cycle(data, *, now=None):
    from analysis.data_acquisition.precipitation.forecast_bundle import synchronize
    from analysis.modelling.forcing.forecast import prepare
    data = Path(data)
    config = configuration(data)
    if not config or not config.get("enabled"):
        raise ValueError("The operational forecast lane is disabled.")
    moment = now or datetime.now(timezone.utc)
    previous = json.loads(status_path(data).read_text()) if status_path(data).is_file() else {}
    policy = config.get("run_policy")
    daily = bool(policy and daily_due(policy, previous, moment))
    # A cycle waiting behind model work always selects the latest adapter run
    # when it actually starts. Never cache or queue intermediate forecast cycles.
    status(data, state="collecting", errors={}, last_error=None, policy=policy)
    try:
        bundle = synchronize(data)
        manifest = json.loads((bundle / "manifest.json").read_text())
        reference = manifest["forecast_reference_time_utc"]
        queued, errors = {}, {}
        trigger_metrics = {}
        existing = list(jobs(data / "jobs"))
        for case in config["cases"]:
            try:
                status(data, state="preparing", forecast_reference_time_utc=reference, preparing_case=case)
                if config.get("prepare_missing"):
                    from analysis.run_control.prepare_case import prepare_case
                    item = next((row for row in cases.register(data) if row["case"] == case), None)
                    if item is None:
                        raise ValueError("Selected catchment is not in the register.")
                    if item["status"] == "available":
                        prepare_case(data, item["station"])
                cases.runnable(data, case)
                if policy and not daily:
                    from analysis.run_control.forecast_trigger import assess
                    trigger_metrics[case] = assess(data, case, bundle, policy, now=moment)
                    if not trigger_metrics[case]["triggered"]:
                        continue
                product = prepare(data, case, bundle)
                same = [item for item in existing if item.get("case") == case and
                        (item.get("settings") or {}).get("event_product") == product and
                        item["status"] in ("queued", "running", "completed", "review", "failed", "cancelled")]
                if same:
                    queued[case] = same[-1]["id"]
                    if same[-1]["status"] in ("failed","cancelled"):
                        errors[case] = "The existing forecast run failed or was cancelled; inspect its log."
                    continue
                settings = {"model":"itzi", "source":"event", "event_product":product,
                            "event_start":0, "event_steps":576, "infiltration":0, "dtmax":.25,
                            "rain_pattern":"field", "infiltration_method":"green_ampt"}
                job = submit(data / "jobs", {"case":case,"scenario":"synthetic","settings":settings})
                job["operational"] = {"forecast_reference_time_utc":reference, "horizon_hours":48,
                                      "experimental":True, "trigger": "daily" if daily else "heavy_rain" if policy else "legacy_poll",
                                      "policy_approval": policy["approval"] if policy else None}
                store(data / "jobs" / job["id"] / "status.json", job)
                queued[case] = job["id"]
            except (OSError, ValueError, RuntimeError) as error:
                errors[case] = str(error)
        finished = all(any(item["id"] == identifier and item["status"] in ("completed","review") for item in existing) for identifier in queued.values())
        updates = {"state": "blocked" if errors else "ready" if not queued or finished else "modelling",
                   "errors": errors, "forecast_reference_time_utc": reference, "preparing_case": None,
                   "trigger_metrics": trigger_metrics, "last_trigger": "daily" if daily else "heavy_rain_check" if policy else "legacy_poll"}
        updates["active_runs"] = list(queued.values()) if not finished else []
        if queued:
            updates["runs"] = queued
        if daily and not errors:
            updates["daily_date"] = moment.astimezone(ZoneInfo(policy["timezone"])).date().isoformat()
        status(data, **updates)
        if errors:
            raise ValueError("Some operational cases could not be prepared: " + "; ".join(f"{case}: {error}" for case,error in errors.items()))
        return queued
    except Exception as error:
        status(data, state="blocked", last_error=str(error))
        raise


def configure(data):
    """Configure an adapter consumer; never create or manage a provider archive."""
    from analysis.data_acquisition.precipitation import shared_weather
    if not shared_weather.configured():
        raise ValueError("Configure the existing weather adapter first.")
    data = Path(data).resolve()
    root = data / "operations"
    root.mkdir(parents=True, exist_ok=True)
    path = root / "forecast.json"
    if path.exists():
        raise FileExistsError("Operational configuration already exists; edit it explicitly.")
    from hymosim.application import load as application_settings
    selected = application_settings().get("forecast_cases", [])
    if not selected:
        raise ValueError("Select forecast catchments in the application definition before configuration.")
    for case in selected:
        cases.runnable(data, case)
    store(path, {"schema_version":1,"enabled":True,"scheduler":"cron","poll_minutes":60,
                 "horizon_hours":48,"cases":selected,
                 "infiltration_method":"green_ampt","initial_moisture":"field_capacity_proxy",
                 "experimental":True, "run_policy": DEFAULT_POLICY, "retention_days": 7, "retention_scope": "automatic"})
    status(data, state="configured", experimental=True)
    return path


def apply_defaults(data):
    """Explicitly adopt provisional defaults in an existing adapter profile."""
    data = Path(data).resolve()
    config = configuration(data)
    if not config:
        raise ValueError("Configure the adapter consumer first.")
    store(data / "operations/forecast.json", {**config, "run_policy": DEFAULT_POLICY,
          "retention_days": 7, "retention_scope": "automatic"})
    local = datetime.now(ZoneInfo(DEFAULT_POLICY["timezone"]))
    baseline = local.date() if local.hour >= DEFAULT_POLICY["daily_hour"] else (local-timedelta(days=1)).date()
    status(data, policy=DEFAULT_POLICY, daily_date=baseline.isoformat())
    return data / "operations/forecast.json"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("configure")
    sub.add_parser("cycle")
    tick = sub.add_parser("tick")
    tick.add_argument("--force", action="store_true", help="Retry before the next hourly check; active work is still protected.")
    sub.add_parser("install-cron")
    sub.add_parser("apply-defaults")
    args = parser.parse_args()
    if args.command == "configure":
        print(configure(args.data))
    elif args.command == "install-cron":
        print(install_cron(args.data))
    elif args.command == "apply-defaults":
        print(apply_defaults(args.data))
    elif args.command == "tick":
        print(json.dumps({"queued": schedule(args.data, trigger="cron", force=args.force)}))
    else:
        print(json.dumps(cycle(args.data)))


if __name__ == "__main__":
    main()
