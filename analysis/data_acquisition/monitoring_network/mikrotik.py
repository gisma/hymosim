#!/usr/bin/env python3
"""Ingest Mikrotik LoRaWAN uplinks into the Burgwaldhydro data directory.

The public repository gisma/mikrotik-burgwald pulls TTN Storage hourly and
commits one merged CSV per device under data/. This module reads those files
from a local checkout or from the repository URL, keeps a raw copy with
provenance and writes one normalised long-format observation file per device.

    python3 analysis/data_acquisition/monitoring_network/mikrotik.py ingest
    python3 analysis/data_acquisition/monitoring_network/mikrotik.py ingest --source ~/dev/mikrotik-burgwald

Outputs below BURGWALDHYDRO_DATA (default ../burgwaldhydro-data):
    raw/mikrotik-burgwald/uplinks/<device>.csv     copy of the source file
    raw/mikrotik-burgwald/uplinks/sources.csv      source, retrieval time, sha256, rows
    observations/mikrotik/<device>.csv             normalised observations
    observations/mikrotik/coverage.csv             rows, period and QC counts per device

Only the Python standard library is used.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from hymosim.application import load as application_settings

DEFAULT_SOURCE = application_settings().get("uplink_source")
OBS_FIELDS = ["time_utc", "device_id", "family", "variable", "value", "unit", "qc"]


def data_root() -> Path:
    repo = Path(__file__).resolve().parents[3]
    return Path(os.environ.get("BURGWALDHYDRO_DATA", repo.parent / "burgwaldhydro-data")).resolve()


# ---------------------------------------------------------------- source access
def _is_url(source: str) -> bool:
    return source.startswith("http://") or source.startswith("https://")


def read_source(source: str, rel: str) -> bytes:
    if _is_url(source):
        with urllib.request.urlopen(f"{source.rstrip('/')}/{rel}", timeout=60) as r:
            return r.read()
    return (Path(source).expanduser() / rel).read_bytes()


def source_revision(source: str) -> str:
    if _is_url(source):
        return ""
    try:
        return subprocess.run(["git", "-C", str(Path(source).expanduser()), "rev-parse", "HEAD"],
                              capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def list_devices(source: str) -> list[str]:
    """Device ids from the files under data/, plus scripts/devices.csv.

    The public devices.csv lists only the devices currently pulled; earlier
    devices keep their committed files, so data/ is the authoritative list.
    """
    ids = set()
    if _is_url(source):
        m = re.match(r"https://raw\.githubusercontent\.com/([^/]+)/([^/]+)/([^/]+)", source.rstrip("/"))
        if m:
            api = f"https://api.github.com/repos/{m[1]}/{m[2]}/contents/data?ref={m[3]}"
            with urllib.request.urlopen(api, timeout=60) as r:
                ids.update(e["name"][:-4] for e in json.load(r) if e["name"].endswith(".csv"))
    else:
        ids.update(p.stem for p in (Path(source).expanduser() / "data").glob("*.csv"))
    try:
        for line in read_source(source, "scripts/devices.csv").decode("utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                ids.add(line.split(",")[0].strip())
    except OSError:
        pass
    return sorted(i for i in ids if not i.endswith("_raw"))


# ---------------------------------------------------------------- normalisation
_FRAC = re.compile(r"\.(\d+)")


def parse_time(value: str) -> str:
    """Return ISO 8601 UTC with second precision; source has nanoseconds."""
    s = value.strip().replace(" ", "T", 1)
    s = _FRAC.sub(lambda m: "." + (m[1] + "000000")[:6], s, count=1)  # Python 3.10 needs 6 digits
    s = re.sub(r"Z$", "+00:00", s)
    t = datetime.fromisoformat(s)
    if t.tzinfo is None:
        raise ValueError(f"timestamp without offset: {value}")
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def family_of(device_id: str, payload: dict) -> str:
    node = str(payload.get("Node_type", "")).upper()
    name = device_id.lower()
    if node == "DDS75-LB" or name.startswith("dds75"):
        return "DDS75-LB"
    if node == "PS-LB" or name.startswith("ps-lb"):
        return "PS-LB"
    if "messages" in payload or "sensecap" in name:
        return "SenseCAP"
    return "unknown"


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def records(device_id: str, row: dict) -> list[dict]:
    """Translate one uplink row into observation records (long format)."""
    t = parse_time(row["received_at"])
    p = json.loads(row.get("payload_json") or "{}")
    fam = family_of(device_id, p)
    out = []

    def add(var, val, unit, qc="ok"):
        if val is not None:
            out.append({"time_utc": t, "device_id": device_id, "family": fam,
                        "variable": var, "value": f"{val:.6g}", "unit": unit, "qc": qc})

    if fam == "DDS75-LB":
        d = _num(p.get("Distance_mm", p.get("Distance")))
        flag = _num(p.get("Sensor_flag"))
        qc = "ok"
        if d == 0:
            qc = "no_echo"
        if flag == 0:
            qc = "sensor_flag_0"
        add("distance", None if d is None else d / 1000.0, "m", qc)
        add("probe_temperature", _num(p.get("TempC_DS18B20")), "degC")
        add("battery", _num(p.get("Bat", p.get("Bat_V"))), "V")
    elif fam == "PS-LB":
        w = _num(p.get("Water_deep_cm"))
        i = _num(p.get("IDC_intput_mA"))
        qc = "ok"
        if w == 0:
            qc = "zero"
        if i is not None and i < 4.0:
            qc = "loop_below_4mA"
        add("water_depth", None if w is None else w / 100.0, "m", qc)
        add("loop_current", i, "mA", "ok" if i is None or i >= 4.0 else "loop_below_4mA")
        add("battery", _num(p.get("Bat_V", p.get("BAT"))), "V")
    elif fam == "SenseCAP":
        by_type = {}
        for m in p.get("messages") or []:
            for item in (m if isinstance(m, list) else [m]):
                if isinstance(item, dict) and item.get("type") is not None:
                    by_type[item["type"]] = _num(item.get("measurementValue"))
        add("rainfall_as_reported", by_type.get("Rain Gauge"), "mm")
        bp = by_type.get("Barometric Pressure")
        add("air_pressure", None if bp is None else (bp / 100.0 if bp > 5000 else bp), "hPa")
        add("air_temperature", by_type.get("Air Temperature"), "degC")
        add("air_humidity", by_type.get("Air Humidity"), "%")
    add("rssi", _num(row.get("rssi")), "dBm")
    add("snr", _num(row.get("snr")), "dB")
    return out


# ---------------------------------------------------------------- ingest
def ingest(source: str, root: Path, devices: list[str] | None = None) -> list[dict]:
    raw_dir = root / "raw" / "mikrotik-burgwald" / "uplinks"
    obs_dir = root / "observations" / "mikrotik"
    raw_dir.mkdir(parents=True, exist_ok=True)
    obs_dir.mkdir(parents=True, exist_ok=True)
    retrieved = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    revision = source_revision(source)
    devices = devices or list_devices(source)
    sources, coverage = [], []
    for dev in devices:
        rel = f"data/{dev}.csv"
        try:
            blob = read_source(source, rel)
        except (OSError, ValueError) as err:
            sources.append({"device_id": dev, "source": f"{source}/{rel}", "revision": revision,
                            "retrieved_at_utc": retrieved, "sha256": "", "rows": 0,
                            "status": f"unavailable: {err}"})
            continue
        (raw_dir / f"{dev}.csv").write_bytes(blob)
        rows = list(csv.DictReader(blob.decode("utf-8").splitlines()))
        seen, obs = set(), []
        for r in rows:
            key = r.get("received_at")
            if not key or key in seen:
                continue
            seen.add(key)
            obs.extend(records(dev, r))
        obs.sort(key=lambda o: (o["time_utc"], o["variable"]))
        with open(obs_dir / f"{dev}.csv", "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=OBS_FIELDS)
            w.writeheader()
            w.writerows(obs)
        main = [o for o in obs if o["variable"] in ("distance", "water_depth", "rainfall_as_reported")]
        coverage.append({
            "device_id": dev,
            "family": obs[0]["family"] if obs else "",
            "uplinks": len(seen),
            "first_utc": obs[0]["time_utc"] if obs else "",
            "last_utc": obs[-1]["time_utc"] if obs else "",
            "primary_ok": sum(o["qc"] == "ok" for o in main),
            "primary_flagged": sum(o["qc"] != "ok" for o in main),
        })
        sources.append({"device_id": dev, "source": f"{source}/{rel}", "revision": revision,
                        "retrieved_at_utc": retrieved, "sha256": hashlib.sha256(blob).hexdigest(),
                        "rows": len(rows), "status": "ok"})
    _write(raw_dir / "sources.csv", sources)
    _write(obs_dir / "coverage.csv", coverage)
    return coverage


def _write(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("ingest", help="copy device CSVs and write normalised observations")
    g.add_argument("--source", default=os.environ.get("MIKROTIK_SOURCE", DEFAULT_SOURCE),
                   help="local checkout of gisma/mikrotik-burgwald or its raw URL")
    g.add_argument("--devices", nargs="*", help="restrict to these device ids")
    a = ap.parse_args(argv)
    if not a.source:
        ap.error("Set --source explicitly or select an application with an authorized uplink source.")
    cov = ingest(a.source, data_root(), a.devices)
    for c in cov:
        print(f"{c['device_id']:14} {c['family']:9} uplinks={c['uplinks']:6} "
              f"{c['first_utc']} .. {c['last_utc']} ok={c['primary_ok']} flagged={c['primary_flagged']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
