"""Check the time-stamp convention of RADOLAN YW against RW and against DWD gauges.

    python3 -m analysis.data_acquisition.precipitation.check_yw_timing run --days 6
    python3 -m analysis.data_acquisition.precipitation.check_yw_timing summary

Why: event_fields treats the YW time stamp as the END of the 5-minute interval. The
RADOLAN composite format description gives the time of measurement but does not say
whether it is the start or the end of the interval, so the assumption is tested.

Test A (YW against RW, both DWD radar products on the same 1 km grid): for every RW
hour stamped T, sum the twelve YW fields under two hypotheses and compare with RW:
    end   : YW stamps T-55 ... T     (stamp = interval end)
    start : YW stamps T-60 ... T-5   (stamp = interval start)
Test B (YW against gauges): DWD documents that the 5-minute gauge stamp marks the end
of the interval (rain[e]H3; the Pluvio Ott gauge lags by about 5 minutes on average).
For each station the YW series at the station pixel is correlated with the gauge series
at lags of -2 ... +2 intervals. Lag 0 at most stations supports the end convention; a
station whose best lag is +1 is consistent with a gauge that reports 5 minutes late.

Days: the wettest days of the station retrieval window with YW and RW archives. Each
day is written to derived/checks/yw_timing/<date>.json and skipped when present, so
the check can be run in chunks.
"""

import argparse
import csv
import gzip
import io
import json
import tarfile
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from analysis.data_acquisition.precipitation import event_fields as ef
from analysis.data_acquisition.precipitation.radolan_yw import MEMBER, decode

# Hesse and surroundings, rows from north (YW decoded north-up, RW ASCII north-up)
ROWS, COLS = slice(330, 630), slice(250, 550)
LAGS = (-2, -1, 0, 1, 2)


def station_series(data):
    win = sorted((data / "observations/dwd_stations_5min").glob("*_*"))[-1]
    with open(win / "stations.csv", newline="", encoding="utf-8") as f:
        meta = {r["station_id"]: r for r in csv.DictReader(f)}
    series = defaultdict(dict)
    with gzip.open(win / "precipitation.csv.gz", "rt", newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            q = (r.get("quality_flag") or "").strip()
            if r["precipitation_mm"] in ("", "NA") or not q.isdigit() or int(q) < ef.MIN_QUALITY:
                continue
            v = float(r["precipitation_mm"])
            if v >= 0:
                series[r["station_id"]][r["interval_end"]] = v
    return meta, series


def wettest_days(series, archives, n):
    total = defaultdict(float)
    for values in series.values():
        for stamp, v in values.items():
            total[stamp[:10]] += v
    days = [d for d, _ in sorted(total.items(), key=lambda kv: -kv[1])]
    out = []
    for d in days:
        day = datetime.strptime(d, "%Y-%m-%d")
        if all((archives / p).is_file() for p in (f"yw/YW-{day:%y%m%d}.tar.gz", f"rw/RW-{day:%Y%m%d}.tar.gz",
                                                    f"yw/YW-{day - timedelta(days=1):%y%m%d}.tar.gz")):
            out.append(d)
        if len(out) == n:
            break
    return out


def read_yw(archives, day):
    fields = {}
    for d in (day - timedelta(days=1), day):
        with tarfile.open(archives / f"yw/YW-{d:%y%m%d}.tar.gz", "r|gz") as tar:
            for member in tar:
                m = MEMBER.fullmatch(Path(member.name).name)
                if not m:
                    continue
                stamp = datetime.strptime(m[1], "%y%m%d%H%M").replace(tzinfo=timezone.utc)
                if d < day and stamp < day.replace(tzinfo=timezone.utc) - timedelta(hours=2):
                    continue
                _, depth, _ = decode(tar.extractfile(member).read())
                fields[stamp] = depth
    return fields


def read_rw(archives, day):
    out = {}
    with tarfile.open(archives / f"rw/RW-{day:%Y%m%d}.tar.gz", "r|gz") as tar:
        for member in tar:
            name = Path(member.name).name
            if not name.endswith(".asc"):
                continue
            stamp = datetime.strptime(name[3:16], "%Y%m%d-%H%M").replace(tzinfo=timezone.utc)
            text = tar.extractfile(member).read().decode("ascii")
            a = np.loadtxt(io.StringIO(text), skiprows=6, dtype=np.float32)
            a[a < 0] = np.nan
            out[stamp] = a / 10.0  # RW ASCII in 1/10 mm (DWD dataset description)
    return out


def test_a(yw, rw):
    res = {}
    for hyp, offsets in (("end", range(-55, 1, 5)), ("start", range(-60, -4, 5))):
        diffs, obs, est = [], [], []
        for t, r in rw.items():
            stamps = [t + timedelta(minutes=o) for o in offsets]
            if not all(s in yw for s in stamps):
                continue
            s = sum(yw[x][ROWS, COLS] for x in stamps)
            r = r[ROWS, COLS]
            ok = np.isfinite(s) & np.isfinite(r) & ((s > 0) | (r > 0))
            obs.append(r[ok])
            est.append(s[ok])
        if not obs:
            continue
        o, e = np.concatenate(obs), np.concatenate(est)
        res[hyp] = {"pixels": int(o.size), "mean_abs_diff_mm": float(np.mean(np.abs(e - o))),
                    "corr": float(np.corrcoef(o, e)[0, 1]) if o.size > 2 else None,
                    "share_within_0p1mm": float(np.mean(np.abs(e - o) <= 0.1))}
    return res


def test_b(yw, meta, series, day):
    stamps = sorted(s for s in yw if s.date() == day.date())
    res = {}
    for sid, values in series.items():
        if sid not in meta:
            continue
        lon, lat = float(meta[sid]["longitude"]), float(meta[sid]["latitude"])
        rx, ry = ef.lonlat_to_radolan(np.array([lon]), np.array([lat]))
        col = int(np.floor((rx[0] - ef.RADOLAN_WEST) / ef.RADOLAN_STEP))
        row = int(np.floor((ef.RADOLAN_NORTH - ry[0]) / ef.RADOLAN_STEP))
        g = np.array([values.get(s.strftime("%Y-%m-%dT%H:%M:%SZ"), np.nan) for s in stamps])
        if np.nansum(g) < 2.0:
            continue
        corr = {}
        for lag in LAGS:   # radar value at stamp t compared with gauge value at stamp t + lag
            r = np.array([yw.get(s - timedelta(minutes=5 * lag), np.full((900, 900), np.nan))[row, col] for s in stamps])
            ok = np.isfinite(r) & np.isfinite(g)
            corr[lag] = float(np.corrcoef(r[ok], g[ok])[0, 1]) if ok.sum() > 10 and np.std(r[ok]) > 0 else None
        valid = {k: v for k, v in corr.items() if v is not None}
        if valid:
            res[sid] = {"station": meta[sid]["station"], "gauge_mm": float(np.nansum(g)), "corr_by_lag": corr,
                        "best_lag": max(valid, key=valid.get)}
    return res


def run(data, days):
    archives = data / "raw/dwd/radolan"
    out_dir = data / "derived/checks/yw_timing"
    out_dir.mkdir(parents=True, exist_ok=True)
    meta, series = station_series(data)
    for d in wettest_days(series, archives, days):
        path = out_dir / f"{d}.json"
        if path.is_file():
            continue
        day = datetime.strptime(d, "%Y-%m-%d")
        yw, rw = read_yw(archives, day), read_rw(archives, day)
        result = {"day": d, "test_a": test_a(yw, rw),
                  "test_b": test_b(yw, meta, series, day.replace(tzinfo=timezone.utc))}
        path.write_text(json.dumps(result, indent=1), encoding="utf-8")
        print(d, json.dumps(result["test_a"]))


def summary(data):
    files = sorted((data / "derived/checks/yw_timing").glob("*.json"))
    a = defaultdict(list)
    lags = defaultdict(list)
    for f in files:
        r = json.loads(f.read_text(encoding="utf-8"))
        for hyp, v in r["test_a"].items():
            a[hyp].append(v)
        for sid, v in r["test_b"].items():
            lags[(sid, v["station"])].append(v["best_lag"])
    print(f"days: {len(files)}")
    for hyp, vs in a.items():
        print(f"A {hyp:5s} mean |YW-RW| {np.mean([v['mean_abs_diff_mm'] for v in vs]):.3f} mm, "
              f"corr {np.mean([v['corr'] for v in vs]):.3f}, within 0.1 mm {np.mean([v['share_within_0p1mm'] for v in vs]):.2f}")
    counts = defaultdict(int)
    for (sid, name), ls in sorted(lags.items()):
        best = max(set(ls), key=ls.count)
        counts[best] += 1
        print(f"B {sid} {name:35s} best lags {ls} -> {best}")
    print("B stations by modal best lag:", dict(sorted(counts.items())))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--days", type=int, default=6)
    r.add_argument("--data", type=Path, default=ef.DATA)
    s = sub.add_parser("summary")
    s.add_argument("--data", type=Path, default=ef.DATA)
    args = ap.parse_args()
    run(args.data, args.days) if args.cmd == "run" else summary(args.data)


if __name__ == "__main__":
    main()
