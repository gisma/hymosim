"""Import existing Burgwald planning and historical device evidence for review.

No device/site assignment or physical ownership is inferred from identifiers.
Run without --apply for a read-only inventory report.
"""

import argparse
import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3

from .registry import Registry, REPOSITORY
from .storage import private_path


def inventory(data):
    data = Path(data).resolve()
    planned = data / "static/monitoring_network/planned_stations.gpkg"
    coverage = data / "observations/mikrotik/coverage.csv"
    result = []
    connection = sqlite3.connect(planned.as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        srs = connection.execute("SELECT srs_id FROM gpkg_contents WHERE table_name = 'planned_stations'").fetchone()
        if not srs or srs[0] != 4326:
            raise ValueError("The planned inventory must declare WGS84 (EPSG:4326).")
        stations = list(connection.execute("SELECT rowid AS inventory_row_key, * FROM planned_stations ORDER BY station_id"))
    finally:
        connection.close()
    for station in stations:
        station_id = str(station["station_id"]).strip() if station["station_id"] is not None else ""
        source_row = station["source_row"] if "source_row" in station.keys() and station["source_row"] is not None else station["inventory_row_key"]
        key = station_id or f"source-row-{source_row}"
        name = (f"Station {station_id}" if station_id else "Unnumbered planning point") + (f" · {station['watercourse']}" if station["watercourse"] else "")
        if station_id:
            result.append(("burgwald-planned-network", key, "stations", {
                "station_id": station_id, "name": name,
                "description": f"Imported planning inventory. Drainage group: {station['drainage_group'] or 'not recorded'}.",
            }, str(planned)))
        expected = [family for flag, family in (("radar", "DDS75-LB"), ("pressure", "PS-LB"), ("hobo", "HOBO")) if station[flag]]
        result.append(("burgwald-planned-network", key, "sites", {
            "site_id": "planned-" + key, "name": name + " · planned location", "station_id": station_id or None,
            "longitude": station["longitude"], "latitude": station["latitude"],
            "position_method": "Existing planned network inventory; not a confirmed sensor survey",
            "record_status": "planned", "source": str(planned) + ("#station_id=" + station_id if station_id else f"#source_row={source_row}"),
            "watercourse": station["watercourse"] or "", "drainage_group": station["drainage_group"] or "",
            "sensor_families": expected, "model_reference": True,
            "description": "Planning position only. Expected sensor types: " + (", ".join(expected) or "not recorded") +
                           ". Device identity, actual position and installation date need field confirmation.",
        }, str(planned)))
    with coverage.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    seen = set()
    for row in rows:
        key = row["device_id"].strip()
        if not key or key in seen:
            raise ValueError("Historical coverage has an empty or duplicate device identifier.")
        seen.add(key)
        observation = data / "observations/mikrotik" / (key + ".csv")
        if observation.parent != (data / "observations/mikrotik") or not observation.is_file():
            raise ValueError("A historical device has no corresponding observation file.")
        with observation.open(encoding="utf-8", newline="") as handle:
            first = next(csv.DictReader(handle), None)
        if not first or first.get("device_id") != key or first.get("family") != row["family"]:
            raise ValueError("Historical device evidence is inconsistent with its coverage record.")
        result.append(("burgwald-historical-devices", key, "devices", {
            "device_id": "archive-" + key, "name": key, "kind": "sensor", "model": row["family"],
            "record_status": "unverified", "source": str(observation),
            "notes": f"Historical source device identifier: {key}. Recorded family: {row['family']}. "
                     f"Archive coverage: {row['first_utc']} to {row['last_utc']}; {row['uplinks']} uplinks. "
                     "Physical identity, ownership, serial number, current condition and site assignment need confirmation. "
                     "Inventory ID is a provisional archive reference, not a confirmed physical serial number.",
        }, str(coverage)))
    return result


def import_inventory(data, database, *, apply=False):
    rows = inventory(data)
    report = {"applied": False, "candidates": {table: sum(row[2] == table for row in rows) for table in ("stations", "sites", "devices")},
              "created": 0, "preserved": 0, "deployments_created": 0,
              "limits": ["Historical identifiers are unverified hardware records, not confirmed current physical inventory.",
                         "Planning flags do not create physical HOBO instruments.",
                         "No device-to-site or sensor-to-gateway assignment is inferred.",
                         "Unrelated Ecowitt data-hub stations are excluded; further Burgwald hardware and gateways need their own evidence."]}
    if not apply:
        return report
    Registry.initialise(database)
    with Registry(database) as registry:
        with registry.connection:
            registry.connection.execute("BEGIN IMMEDIATE")
            for dataset, key, table, record, source in rows:
                previous = registry.connection.execute(
                    "SELECT record_id FROM import_records WHERE dataset_id = ? AND record_key = ? AND table_name = ?",
                    (dataset, key, table)).fetchone()
                if previous:
                    registry.get(table, previous[0])
                    report["preserved"] += 1
                    continue
                method = {"stations": registry.add_station, "sites": registry.add_site, "devices": registry.add_device}[table]
                method(**record)
                identity = {"stations": "station_id", "sites": "site_id", "devices": "device_id"}[table]
                registry.connection.execute("INSERT INTO import_records VALUES (?, ?, ?, ?, ?, ?)",
                    (dataset, key, table, record[identity], source, datetime.now(timezone.utc).isoformat()))
                report["created"] += 1
    report["applied"] = True
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path(os.environ.get("BURGWALDHYDRO_DATA", REPOSITORY.parent / "burgwaldhydro-data")))
    parser.add_argument("--database", type=Path)
    parser.add_argument("--apply", action="store_true", help="Write the reviewed records to the persistent registry")
    args = parser.parse_args()
    try:
        report = import_inventory(args.data, args.database or private_path(args.data, "stations.sqlite3"), apply=args.apply)
        print(json.dumps(report, indent=2))
    except (ValueError, KeyError, OSError, sqlite3.Error) as error:
        parser.exit(2, f"Inventory import: {error}\n")


if __name__ == "__main__":
    main()
