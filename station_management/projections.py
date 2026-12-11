"""Small read-only analysis interfaces generated from the station registry."""

import argparse
import csv
import hashlib
import json
import os
import re
from pathlib import Path
import sys
import tempfile

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from station_management.registry import Registry
from station_management.storage import private_path

ASSIGN_FIELDS = ["site_id", "watercourse", "sensor_family", "device_id", "reference_height_m",
                 "sensor_offset_m", "baro_corrected", "valid_from_utc", "valid_to_utc", "source", "note",
                 "assignment_id", "inventory_device_id", "deployment_id", "issues"]


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def assignments(data):
    with Registry(private_path(data, "stations.sqlite3")) as registry:
        rows = []
        for assignment in registry.list("assignments"):
            site = registry.get("sites", assignment["site_id"])
            stream = registry.get("streams", assignment["stream_id"]) if assignment["stream_id"] else None
            issues = registry.assignment_issues(assignment)
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", assignment["site_id"]):
                issues.append("unsupported_site_identifier")
            if assignment["sensor_family"] not in ("DDS75-LB", "PS-LB"):
                issues.append("family_not_streamed")
            elif assignment["reference_height_m" if assignment["sensor_family"] == "DDS75-LB" else "sensor_offset_m"] is None:
                issues.append("no_reference_geometry")
            if stream and stream["collector"] != "mikrotik":
                issues.append("collector_not_supported")
            rows.append({**{key: assignment[key] for key in ASSIGN_FIELDS if key in assignment},
                         "watercourse": site["watercourse"], "device_id": stream["source_device_id"] if stream else "",
                         "inventory_device_id": stream["device_id"] if stream else "", "issues": ",".join(issues)})
        return rows


def model_sites(data):
    with Registry(private_path(data, "stations.sqlite3")) as registry:
        return [{"site_id": row["site_id"], "station_id": row["station_id"], "longitude": row["longitude"],
                 "latitude": row["latitude"], "watercourse": row["watercourse"], "drainage_group": row["drainage_group"],
                 "radar": int("DDS75-LB" in row["sensor_families"]), "pressure": int("PS-LB" in row["sensor_families"]),
                 "hobo": int("HOBO" in row["sensor_families"]), "record_status": row["record_status"], "source": row["source"]}
                for row in registry.list("sites") if row["model_reference"] and row["kind"] == "measurement"
                and row["longitude"] is not None]


def stage_inputs(data):
    rows = assignments(data)
    observations = {}
    for row in rows:
        if row["device_id"]:
            path = Path(data) / "observations/mikrotik" / (row["device_id"] + ".csv")
            info = path.stat() if path.is_file() else None
            observations[row["device_id"]] = [info.st_size, info.st_mtime_ns] if info else None
    return {"assignment_revision": fingerprint(rows), "observations": observations}


def export(data, kind="assignments"):
    rows = assignments(data) if kind == "assignments" else model_sites(data)
    fields = ASSIGN_FIELDS if kind == "assignments" else ["site_id", "station_id", "longitude", "latitude", "watercourse",
                                                         "drainage_group", "radar", "pressure", "hobo", "record_status", "source"]
    out = private_path(data, "stations.sqlite3").parent / "exports" / (kind + ".csv")
    out.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    descriptor, temporary = tempfile.mkstemp(dir=out.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
        os.replace(temporary, out)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--kind", choices=("assignments", "model_sites"), default="assignments")
    args = parser.parse_args()
    print(export(args.data, args.kind))
