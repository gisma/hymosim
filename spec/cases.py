"""Catchment register: delineated catchments, their review state, releases and case status.

Standard library only, so that the web manager can use it without GDAL.

A catchment is one row of `candidate_catchments` in derived/catchments/delineation.gpkg.
Its hydraulic case is called `station_<id>` and owns these folders in the data directory:

    derived/domain/<id>/          domain package (build_domain.py)
    derived/itzi/station_<id>/    hydraulic case shared by Itzi and LISFLOOD-FP (prepare.py)
    published/viewer/station_<id>/  case layers on the model grid (time_layers.py)
    published/web/station_<id>/   map and data snapshot for the web pages (publish_web.py)
    derived/events/station_<id>/  rainfall event products on the case grid (event_fields.py)

A catchment with a delineation review flag can only be prepared after the project lead has
released it. Releases are decisions and are kept in static/catchments/releases.csv with the
date and the reason given.

    python3 -m spec.cases list
    python3 -m spec.cases release 108 --reason "Outlet cell checked: downstream of the Liederbach confluence"
    python3 -m spec.cases hold 121 --reason "Eder tributaries: inclusion to be decided in the project"
"""

import argparse
import csv
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import sqlite3
from types import SimpleNamespace

from station_management.projections import model_sites
from station_management.storage import private_path

from hymosim.application import data_root, load as application_settings

DATA = data_root()
DEFAULT_CASE = application_settings()["default_case"]
CASE = re.compile(r"station_[A-Za-z0-9_-]{1,40}")
DELINEATION = "derived/catchments/delineation.gpkg"
RELEASES = "static/catchments/releases.csv"
RELEASE_FIELDS = ["station_id", "review", "released_utc", "reason"]
HOLDS = "static/catchments/holds.csv"   # catchments set aside by project decision
HOLD_FIELDS = ["station_id", "held_utc", "reason"]

# Review flags written by analysis/model_core/outlets.R (snap_outlet).
REVIEW_TEXT = {
    "terrain_only": "No mapped watercourse near the site; the outlet follows the terrain flow path only.",
    "nearby_watercourse": "The site was matched to a nearby mapped watercourse with a different name.",
    "multiple_flow_paths": "Another strong flow path within the search radius drains past the chosen cell.",
    "mapped_flow_disagreement": "A nearby flow has more than ten times the contributing area of the chosen cell.",
    "long_shift": "The outlet cell lies more than three raster cells from the surveyed site.",
    "junction_in_inventory": "The site name refers to a confluence; check that the outlet cell lies on the intended side of it.",
    "outside_terrain": "The site lies outside the terrain raster.",
    "no_flow_cell": "No suitable flow cell was found near the site.",
}


def identifier(station):
    """Folder name of a station, as used by build_domain.py ('122 neu' -> '122_neu')."""
    name = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(station)).strip("_")
    if not name:
        raise ValueError(f"Station {station!r} has no usable identifier")
    return name


def case_name(station):
    return "station_" + identifier(station)


def check_case(case):
    if not isinstance(case, str) or not CASE.fullmatch(case):
        raise ValueError("Unknown catchment case")
    return case


def paths(data, case=DEFAULT_CASE):
    check_case(case)
    data = Path(data)
    return SimpleNamespace(
        domain=data / "derived/domain" / case[len("station_"):],
        case=data / "derived/itzi" / case,
        viewer=data / "published/viewer" / case,
        web=data / "published/web" / case,
        events=data / "derived/events" / case,
    )


def runnable(data, case):
    """Require a prepared case that passes the current catchment register."""
    p = paths(data, case)
    if (Path(data) / DELINEATION).is_file():
        for item in register(data):
            if item["case"] == case:
                _require_eligible(item)
                break
        else:
            raise ValueError(f"No delineated catchment for case {case}")
    else:
        # A standalone, prepared case can be run without the regional GeoPackage.
        for station, hold_record in holds(data).items():
            if case_name(station) == case:
                raise ValueError(f"Station {station} is on hold: {hold_record['reason']}")
    if not (p.case / "case.json").is_file() or not (p.viewer / "grid.json").is_file():
        raise ValueError(f"The catchment {case} has no prepared hydraulic case yet")
    return p


def _catchments(data):
    path = Path(data) / DELINEATION
    if not path.is_file():
        return []
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute("select * from candidate_catchments")]
    finally:
        con.close()


def releases(data):
    path = Path(data) / RELEASES
    if not path.is_file():
        return {}
    with path.open(newline="", encoding="utf-8") as handle:
        return {row["station_id"]: row for row in csv.DictReader(handle)}


def holds(data):
    path = Path(data) / HOLDS
    if not path.is_file():
        return {}
    with path.open(newline="", encoding="utf-8") as handle:
        return {row["station_id"]: row for row in csv.DictReader(handle)}


def hold(data, station, reason):
    """Set a catchment aside (not prepared, not offered for runs) until the project decides."""
    reason = " ".join(str(reason or "").split())
    if not 10 <= len(reason) <= 500:
        raise ValueError("Give a reason of 10 to 500 characters for the hold")
    item = entry(data, station)
    rows = [r for r in holds(data).values() if r["station_id"] != item["station"]]
    rows.append({"station_id": item["station"], "held_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                 "reason": reason})
    path = Path(data) / HOLDS
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".csv.partial")
    with temporary.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=HOLD_FIELDS)
        writer.writeheader()
        writer.writerows(sorted(rows, key=lambda r: r["station_id"]))
    temporary.replace(path)
    return rows[-1]


def register(data):
    """All delineated catchments with review flags, release and preparation status.

    status: blocked (open terrain coverage, cannot be released), review (flag not yet
    released), available (may be prepared), ready (case and layers exist).
    """
    released, held = releases(data), holds(data)
    references = None
    if private_path(data, "stations.sqlite3").is_file():
        references = {r["station_id"]: r for r in model_sites(data) if r["station_id"] is not None}
    out = []
    for row in _catchments(data):
        station = str(row["station_id"])
        reference = references.get(station) if references is not None else None
        outdated = references is not None and (not reference or
            (reference["longitude"], reference["latitude"]) != (row.get("longitude"), row.get("latitude")) or
            reference["watercourse"] != (row["watercourse"] or "") or
            reference["drainage_group"] != (row["drainage_group"] or "") or
            (row.get("site_id") is not None and row["site_id"] != reference["site_id"]))
        case = case_name(station)
        p = paths(data, case)
        flags = [f for f in (row["review"] or "").split("|") if f]
        release = released.get(station)
        if release and release["review"] != (row["review"] or ""):
            release = None   # the delineation changed after the release
        open_coverage = bool(row["coverage_open"] or row["touches_terrain_edge"] or row["upstream_may_extend"])
        ready = (p.case / "case.json").is_file() and (p.viewer / "grid.json").is_file()
        if outdated:
            status = "outdated"
        elif station in held:
            status = "on_hold"
        elif open_coverage:
            status = "blocked"
        elif flags and not release:
            status = "review"
        elif ready:
            status = "ready"
        else:
            status = "available"
        out.append({
            "station": station, "case": case, "watercourse": reference["watercourse"] if reference else row["watercourse"],
            "drainage_group": reference["drainage_group"] if reference else row["drainage_group"], "area_km2": row["area_km2"],
            "registry_site_id": reference["site_id"] if reference else None, "model_stale": outdated,
            "review": flags, "review_text": [REVIEW_TEXT.get(f, f) for f in flags],
            "released": release, "coverage_open": open_coverage, "shift_m": row["shift_m"],
            "evidence": row["evidence"], "domain_built": (p.domain / "domain.json").is_file(),
            "case_built": (p.case / "case.json").is_file(), "status": status, "hold": held.get(station),
        })
    return sorted(out, key=lambda r: r["station"])


def entry(data, station):
    found = [r for r in register(data) if r["station"] == str(station)]
    if not found:
        raise ValueError(f"No delineated catchment for station {station}")
    return found[0]


def may_prepare(data, station):
    """Raise unless the catchment may be prepared (no open flag, or released)."""
    item = entry(data, station)
    _require_eligible(item)
    return item


def _require_eligible(item):
    station = item["station"]
    if item["status"] == "outdated":
        raise ValueError(f"Station {station}: rebuild model geometry from the current station registry before preparing or running this case")
    if item["status"] == "on_hold":
        raise ValueError(f"Station {station} is on hold: {item['hold']['reason']}")
    if item["status"] == "blocked":
        raise ValueError(f"Station {station}: the terrain coverage of the catchment is open")
    if item["status"] == "review":
        raise ValueError(f"Station {station} has unreleased review flags: {', '.join(item['review'])}")


def release(data, station, reason):
    """Record the project lead's release of a flagged catchment."""
    reason = " ".join(str(reason or "").split())
    if not 10 <= len(reason) <= 500:
        raise ValueError("Give a reason of 10 to 500 characters for the release")
    item = entry(data, station)
    if item["status"] == "outdated":
        _require_eligible(item)
    if not item["review"]:
        raise ValueError(f"Station {station} has no review flags to release")
    if item["coverage_open"]:
        raise ValueError(f"Station {station}: open terrain coverage cannot be released")
    path = Path(data) / RELEASES
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = list(releases(data).values())
    rows = [r for r in rows if r["station_id"] != item["station"]]
    record = {"station_id": item["station"], "review": "|".join(item["review"]),
              "released_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "reason": reason}
    rows.append(record)
    temporary = path.with_suffix(".csv.partial")
    with temporary.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=RELEASE_FIELDS)
        writer.writeheader()
        writer.writerows(sorted(rows, key=lambda r: r["station_id"]))
    temporary.replace(path)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=DATA)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    for name in ("release", "hold"):
        r = sub.add_parser(name)
        r.add_argument("station")
        r.add_argument("--reason", required=True)
    args = parser.parse_args()
    if args.command in ("release", "hold"):
        print((release if args.command == "release" else hold)(args.data, args.station, args.reason))
        return
    for item in register(args.data):
        flags = ",".join(item["review"]) or "-"
        print(f"{item['station']:8} {item['status']:9} {item['area_km2']:7.2f} km2  {flags:30} {item['watercourse']}")


if __name__ == "__main__":
    main()
