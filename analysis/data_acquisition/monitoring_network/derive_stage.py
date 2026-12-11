#!/usr/bin/env python3
"""Derive water level series at monitoring sites from normalised sensor observations.

    python3 analysis/data_acquisition/monitoring_network/derive_stage.py init
    python3 analysis/data_acquisition/monitoring_network/derive_stage.py derive

`init` exports a read-only assignment projection from the station registry.
Legacy CSV files are migration evidence and are never read during derivation.

`derive` writes derived/stage/<site_id>.csv for every assignment row that has
a device and the geometry its method needs, and derived/stage/report.csv for all
rows. Methods:

    DDS75-LB  stage_m = reference_height_m - distance_m
              reference_height_m: sensor face above the site's stage datum
    PS-LB     stage_m = water_depth_m + sensor_offset_m
              sensor_offset_m: probe height above the stage datum

Only observations with qc == ok enter. Barometric state of PS-LB values is
carried from the assignment (baro_corrected yes/no/unknown) into the qc column.
Discharge requires a rating relation and is not derived here.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from mikrotik import data_root  # noqa: E402

from station_management.projections import ASSIGN_FIELDS, assignments, export, stage_inputs


def init(root: Path) -> Path:
    out = export(root)
    print(f"Registry projection: {out}")
    return out


def _in_window(t: str, start: str, end: str) -> bool:
    instant = datetime.fromisoformat(t.replace("Z", "+00:00"))
    if instant.tzinfo is None:
        raise ValueError("Observations must carry an explicit time reference.")
    return (not start or instant >= datetime.fromisoformat(start.replace("Z", "+00:00"))) and (not end or instant < datetime.fromisoformat(end.replace("Z", "+00:00")))


def _float(x: str):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def derive(root: Path) -> list[dict]:
    inputs = stage_inputs(root)
    assignment_rows = assignments(root)
    obs_dir = root / "observations" / "mikrotik"
    out_dir = root / "derived" / "stage"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "registry-input.json").unlink(missing_ok=True)
    report, per_site = [], {}
    for a in assignment_rows:
        fam, dev = a["sensor_family"], a["device_id"].strip()
        status = "derived"
        if a["issues"]:
            status = a["issues"].split(",")[0]
        elif fam not in ("DDS75-LB", "PS-LB"):
            status = "family_not_streamed"
        elif not dev:
            status = "no_device"
        else:
            geom = _float(a["reference_height_m"] if fam == "DDS75-LB" else a["sensor_offset_m"])
            src = obs_dir / f"{dev}.csv"
            if geom is None:
                status = "no_reference_geometry"
            elif not src.exists():
                status = "no_observations"
        n = 0
        if status == "derived":
            var = "distance" if fam == "DDS75-LB" else "water_depth"
            baro = {"yes": "ok", "no": "baro_uncorrected"}.get(a["baro_corrected"], "baro_unknown")
            with src.open(encoding="utf-8", newline="") as handle:
                for o in csv.DictReader(handle):
                    if o["variable"] != var or o["qc"] != "ok":
                        continue
                    if not _in_window(o["time_utc"], a["valid_from_utc"], a["valid_to_utc"]):
                        continue
                    if o["unit"] != "m":
                        raise ValueError("Stage derivation requires distance or water depth in metres.")
                    v = float(o["value"])
                    if not math.isfinite(v):
                        raise ValueError("Stage derivation requires finite observations.")
                    if fam == "DDS75-LB":
                        stage, method, qc = geom - v, "reference_height_minus_distance", "ok"
                    else:
                        stage, method, qc = v + geom, "water_depth_plus_offset", baro
                    per_site.setdefault(a["site_id"], []).append({
                        "time_utc": o["time_utc"], "site_id": a["site_id"], "device_id": dev,
                        "stage_m": f"{stage:.4f}", "method": method, "qc": qc})
                    n += 1
        if status == "derived" and not n:
            status = "no_accepted_observations"
        report.append({"site_id": a["site_id"], "sensor_family": fam, "device_id": dev,
                       "status": status, "values": n})
    # Withdraw outputs for removed, unconfirmed or no longer productive assignments.
    for previous in out_dir.glob("*.csv"):
        if previous.name != "report.csv" and previous.stem not in per_site:
            previous.unlink()
    for site, rows in per_site.items():
        rows.sort(key=lambda r: (r["time_utc"], r["device_id"]))
        with open(out_dir / f"{site}.csv", "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
    with open(out_dir / "report.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["site_id", "sensor_family", "device_id", "status", "values"])
        w.writeheader()
        w.writerows(report)
    if stage_inputs(root) != inputs:
        raise ValueError("Registry or observations changed during derivation; rerun before using the outputs.")
    (out_dir / "registry-input.json").write_text(json.dumps(inputs, indent=2) + "\n")
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=["init", "derive"])
    a = ap.parse_args(argv)
    root = data_root()
    if a.cmd == "init":
        init(root)
    else:
        rep = derive(root)
        counts = {}
        for r in rep:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
        print(", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
