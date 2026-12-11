"""One-way, transactional transfer of the former parallel station metadata.

Original rows are retained in the private registry, including unused columns and
empty/zero values. Source files remain provenance and are never overwritten.
"""

import argparse
import csv
import hashlib
import json
from pathlib import Path
import sqlite3

from .registry import Registry
from .storage import private_path


def migrate(data, database=None):
    data = Path(data).resolve()
    database = database or private_path(data, "stations.sqlite3")
    Registry.migrate(database)
    with Registry(database) as registry:
        con = registry.connection
        with con:
            con.execute("BEGIN IMMEDIATE")
            if con.execute("SELECT 1 FROM source_records WHERE record_id='parallel-transfer-complete'").fetchone():
                return {"already_transferred": True}
            count = 0

            def evidence(dataset, key, path, row):
                nonlocal count
                identity = hashlib.sha256((dataset + "\0" + str(key)).encode()).hexdigest()
                con.execute("INSERT INTO source_records VALUES (?,?,?,?,?)",
                            (identity, dataset, str(key), str(path), json.dumps(row, ensure_ascii=False, sort_keys=True)))
                count += 1

            planned = data / "static/monitoring_network/planned_stations.gpkg"
            if planned.is_file():
                source = sqlite3.connect(planned.as_uri() + "?mode=ro", uri=True)
                source.row_factory = sqlite3.Row
                try:
                    for row in source.execute("SELECT rowid AS inventory_row_key,* FROM planned_stations"):
                        row = dict(row)
                        key = str(row["station_id"]) if row["station_id"] is not None else "source-row-" + str(row.get("source_row") or row["inventory_row_key"])
                        evidence("legacy-planning", key, planned, {k: v.hex() if isinstance(v, bytes) else v for k, v in row.items()})
                        imported = con.execute("SELECT record_id FROM import_records WHERE dataset_id='burgwald-planned-network' AND table_name='sites' AND record_key=?", (key,)).fetchone()
                        if not imported:
                            raise ValueError(f"Planning site {key} has not been imported; run import_existing first.")
                        site = registry.get("sites", imported[0])
                        families = [f for k, f in (("radar", "DDS75-LB"), ("pressure", "PS-LB"), ("hobo", "HOBO")) if row[k]]
                        # Only the newly introduced context fields are filled. All
                        # reviewed identity, position and hardware edits survive.
                        con.execute("UPDATE sites SET watercourse=?,drainage_group=?,sensor_families=?,model_reference=1 WHERE site_id=?",
                                    (site["watercourse"] or row["watercourse"] or "", site["drainage_group"] or row["drainage_group"] or "",
                                     json.dumps(site["sensor_families"] or families), imported[0]))
                finally:
                    source.close()
            csv_paths = ("observations/mikrotik/coverage.csv", "raw/mikrotik-burgwald/uplinks/sources.csv",
                         "static/monitoring_network/sources.csv", "static/sources.csv",
                         "static/monitoring_network/sensor_assignment.csv")
            for relative in csv_paths:
                path = data / relative
                if not path.is_file():
                    continue
                with path.open(encoding="utf-8-sig", newline="") as handle:
                    rows = list(csv.DictReader(handle))
                for index, row in enumerate(rows, 1):
                    evidence(relative, index, path, row)
                    if relative == "observations/mikrotik/coverage.csv":
                        device = con.execute("SELECT record_id FROM import_records WHERE dataset_id='burgwald-historical-devices' AND table_name='devices' AND record_key=?", (row["device_id"],)).fetchone()
                        if not device:
                            raise ValueError("An archived device has not been imported: " + row["device_id"])
                        existing = con.execute("SELECT stream_id FROM streams WHERE collector='mikrotik' AND source_device_id=?", (row["device_id"],)).fetchone()
                        if not existing:
                            registry.add_stream("mikrotik:" + row["device_id"], device[0], "mikrotik", row["device_id"], row["family"], str(path))
                    elif relative.endswith("sensor_assignment.csv"):
                        # The former CSV's site_id was the logical station ID.
                        matches = con.execute("SELECT site_id FROM sites WHERE station_id=? AND model_reference=1", (row["site_id"],)).fetchall()
                        if len(matches) != 1:
                            raise ValueError("Legacy assignment site cannot be resolved uniquely: " + row["site_id"])
                        stream = None
                        if row["device_id"]:
                            stream = con.execute("SELECT stream_id FROM streams WHERE collector='mikrotik' AND source_device_id=?", (row["device_id"],)).fetchone()
                            if not stream:
                                raise ValueError("Legacy assignment references an unknown source: " + row["device_id"])
                        # Preserve the exact old row in evidence. Existing rows
                        # were never reviewed by this new administration workflow.
                        con.execute("INSERT INTO assignments VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                    ("legacy-assignment-" + str(index), matches[0][0], stream[0] if stream else None, None,
                                     row["sensor_family"], row["reference_height_m"] or None, row["sensor_offset_m"] or None,
                                     row["baro_corrected"] if row["baro_corrected"] in ("yes", "no") else "unknown",
                                     row["valid_from_utc"], row["valid_to_utc"], row["source"], row["note"], "unverified"))
            report = {"source_rows": count, "assignments": len(registry.list("assignments")), "streams": len(registry.list("streams"))}
            con.execute("INSERT INTO source_records VALUES (?,?,?,?,?)", ("parallel-transfer-complete", "migration", "complete", "station_management.migration", json.dumps(report)))
            return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--database", type=Path)
    args = parser.parse_args()
    print(json.dumps(migrate(args.data, args.database), indent=2))


if __name__ == "__main__":
    main()
