"""Explicit, optional preparation/forecast batch through the existing adapters."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path

from spec import cases
from spec.job_protocol import jobs, store, submit


def plan(data, selected):
    if not isinstance(selected, list) or not selected or len(selected) > 200 or not all(isinstance(case, str) for case in selected) or len(set(selected)) != len(selected):
        raise ValueError("Select one or more distinct catchment cases.")
    registered = {item["case"]: item for item in cases.register(data)}
    result = []
    for case in selected:
        cases.check_case(case)
        item = registered.get(case)
        if not item or item["status"] not in ("ready", "available"):
            raise ValueError(f"Catchment {case} is not released for this batch.")
        result.append(item)
    return result


def execute(data, selected, action):
    from analysis.run_control.prepare_case import prepare_case
    from analysis.data_acquisition.precipitation.forecast_bundle import synchronize
    from analysis.modelling.forcing.forecast import prepare
    data = Path(data).resolve()
    if action not in ("prepare", "compute", "prepare_and_compute"):
        raise ValueError("Unknown catchment batch action.")
    items = plan(data, selected)
    report = {"action": action, "cases": {}, "errors": {}}
    bundle = synchronize(data) if action != "prepare" else None
    for item in items:
        case = item["case"]
        try:
            # Recheck the register when the queued task starts, not just at click time.
            cases.may_prepare(data, item["station"])
            if item["status"] != "ready" and action in ("prepare", "prepare_and_compute"):
                prepare_case(data, item["station"])
            cases.runnable(data, case)
            if action == "prepare":
                report["cases"][case] = {"prepared": True}
                continue
            product = prepare(data, case, bundle)
            existing = next((job for job in jobs(data / "jobs") if job.get("case") == case
                             and (job.get("settings") or {}).get("event_product") == product
                             and job["status"] in ("queued", "running")), None)
            if existing:
                (data / "jobs" / existing["id"] / "manual-retention.request").write_text(datetime.now(timezone.utc).isoformat())
                report["cases"][case] = {"run": existing["id"], "reused": True}
                continue
            settings = {"model": "itzi", "source": "event", "event_product": product,
                        "event_start": 0, "event_steps": 576, "infiltration": 0, "dtmax": .25,
                        "rain_pattern": "field", "infiltration_method": "green_ampt"}
            job = submit(data / "jobs", {"case": case, "scenario": "synthetic", "settings": settings})
            # Explicitly requested batch runs are manual and excluded from rotation.
            job["manual_batch"] = True
            store(data / "jobs" / job["id"] / "status.json", job)
            report["cases"][case] = {"run": job["id"], "reused": False}
        except (OSError, ValueError, RuntimeError) as error:
            report["errors"][case] = str(error)
    root = data / "operations"
    root.mkdir(exist_ok=True)
    store(root / "catchment-batch-status.json", {**report, "updated_utc": datetime.now(timezone.utc).isoformat()})
    if report["errors"]:
        raise ValueError("Some catchments could not be prepared or queued: " + json.dumps(report["errors"]))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--action", choices=("prepare", "compute", "prepare_and_compute"), required=True)
    parser.add_argument("--cases", nargs="+", required=True)
    args = parser.parse_args()
    print(json.dumps(execute(args.data, args.cases, args.action)))
