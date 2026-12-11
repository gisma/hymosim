"""Run Itzi on a hydraulic case with a pilot recipe and check its water balance."""

import argparse
import csv
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from datetime import datetime, timedelta

from analysis.modelling.dynamic.itzi.job_input import define_input
from spec.cases import DEFAULT_CASE
from spec.pilot_recipe import settings

DATA = Path(__file__).resolve().parents[5] / "burgwaldhydro-data"


def balance(path, expected, start=datetime(2000, 1, 1), end=datetime(2000, 1, 1, 1), require_outflow=True):
    with path.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    volumes = ("rainfall_volume", "boundary_volume", "infiltration_volume", "inflow_volume",
               "losses_volume", "drainage_network_volume", "volume_error")
    duration = int((end - start).total_seconds() / 60)
    schedule = [start + timedelta(minutes=5 * i) for i in range(duration // 5 + 1)]
    if [row["simulation_time"] for row in rows] != [value.isoformat(sep=" ") for value in schedule]:
        raise ValueError("Itzi did not complete all requested output steps")
    sums = {name: math.fsum(float(row[name]) for row in rows) for name in volumes}
    initial = float(rows[0]["domain_volume"])
    final = float(rows[-1]["domain_volume"])
    stored = final - initial
    other_fluxes = math.fsum(sums[name] for name in volumes
                             if name not in {"rainfall_volume", "volume_error"})
    # The configured uniform pulse supplies an analytical rain volume. The Itzi
    # 26.6 single-precision raster reduction can bias the reported input volume.
    residual = expected + other_fluxes - stored
    tolerance = max(1.0, .001 * expected)
    flags = {
        "outlet_passed_water": sums["boundary_volume"] < 0,
        "volume_residual_within_tolerance": abs(residual) <= tolerance,
        "numerical_volume_error_within_tolerance": abs(sums["volume_error"]) <= tolerance,
    }
    return {
        "duration_minutes": duration, "statistics_rows": len(rows),
        "expected_rain_m3": expected, "reported_rain_m3": sums["rainfall_volume"],
        "reported_rain_difference_m3": sums["rainfall_volume"] - expected,
        "outflow_m3": -sums["boundary_volume"], "stored_m3": stored,
        "residual_m3": residual, "reported_numerical_error_m3": sums["volume_error"],
        "tolerance_m3": tolerance, "checks": flags, "passed": all(value for key, value in flags.items() if require_outflow or key != "outlet_passed_water"),
    }


def run(case, output, grass, itzi, configuration=None, viewer=None, live_log=None):
    configuration = settings(configuration)
    manifest = json.loads((case / "case.json").read_text(encoding="utf-8"))
    executable = shutil.which(itzi)
    if executable is None:
        raise FileNotFoundError(f"Cannot find Itzi executable: {itzi}")
    itzi_version = subprocess.check_output([executable, "version"], text=True).strip()
    if itzi_version != manifest["itzi_version"]:
        raise ValueError(f"Expected Itzi {manifest['itzi_version']}, got {itzi_version}")
    grass_version = subprocess.check_output([grass, "--config", "version"], text=True).strip()
    match = re.match(r"(\d+)\.(\d+)", grass_version)
    if not match or tuple(map(int, match.groups())) < (8, 4):
        raise ValueError(f"Itzi {itzi_version} requires GRASS 8.4 or higher")
    env = os.environ.copy()
    env["TZ"] = "UTC"
    env["PATH"] = os.pathsep.join((str(Path(executable).parent), env["PATH"]))
    # GRASS from a conda environment that is not activated does not find its PROJ and GDAL data
    # ("Cannot find proj.db"); point it to the data of the environment that holds the executable.
    prefix = Path(shutil.which(grass) or grass).resolve().parent.parent
    for variable, folder in (("PROJ_DATA", "share/proj"), ("GDAL_DATA", "share/gdal")):
        if (prefix / folder).is_dir():
            env.setdefault(variable, str(prefix / folder))
    from analysis.run_control.runtime import solver_threads
    env["OMP_NUM_THREADS"] = str(solver_threads(case.parents[2], env))
    wrapper = Path(__file__).with_name("run_grass.sh")
    temporary_project = "--tmp-project" if tuple(map(int, match.groups())) >= (8, 5) else "--tmp-location"
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        raise FileExistsError(output)
    with tempfile.TemporaryDirectory(dir=output.parent) as directory:
        work = Path(directory) / "run"
        work.mkdir()
        expected, start, end = define_input(case, viewer, work, configuration, manifest)
        log_path = live_log or work / "itzi.log"
        with log_path.open("w", encoding="utf-8") as log:
            process = subprocess.run(
                [grass, temporary_project, "EPSG:25832", "--exec", "bash", str(wrapper), str(case),
                 executable, configuration["source"], str(configuration["intensity"]),
                 str(configuration["infiltration"])],
                cwd=work, env=env, stdout=log, stderr=subprocess.STDOUT,
            )
        if live_log:
            shutil.copyfile(log_path, work / "itzi.log")
        if process.returncode != 0:
            lines = (work / "itzi.log").read_text(encoding="utf-8", errors="replace").splitlines()
            print("\n".join(line for line in lines[-100:] if not line.startswith("Time:"))[-2500:])
            raise RuntimeError(f"GRASS or Itzi failed with status {process.returncode}")
        result = balance(work / "water_balance.csv", expected, start, end, require_outflow=False)
        result.update(itzi_version=itzi_version, grass_version=grass_version, settings=configuration,
                      threads=int(env["OMP_NUM_THREADS"]), niceness=os.nice(0),
                      start_utc=start.isoformat() + "Z", end_utc=end.isoformat() + "Z")
        if configuration.get("infiltration_method") == "green_ampt":
            partition = work / "rainfall_partition.json"
            if partition.is_file():
                result["rainfall_partition"] = json.loads(partition.read_text())
            else:
                product = json.loads((case.parents[2] / "derived/events" / case.name /
                                      configuration["event_product"] / "product.json").read_text())
                if configuration["event_start"] == 0 and configuration["event_steps"] == product["intervals"]:
                    result["rainfall_partition"] = {key: product["infiltration"][key] for key in
                                                   ("gross_rain_m3", "effective_rain_m3", "infiltrated_m3")}
            result["experimental"] = True
        (work / "summary.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        work.rename(output)
    print(json.dumps(result, indent=2))
    return result["passed"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", type=Path, default=DATA / "derived/itzi" / DEFAULT_CASE)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--grass", default="grass")
    parser.add_argument("--itzi", default="itzi")
    parser.add_argument("--recipe", type=Path)
    parser.add_argument("--viewer", type=Path, help="published case layers (default: published/viewer/<case>)")
    parser.add_argument("--live-log", type=Path)
    args = parser.parse_args()
    if args.viewer is None:
        args.viewer = args.case.parents[2] / "published/viewer" / args.case.name
    output = args.output or args.case / "synthetic_result"
    configuration = json.loads(args.recipe.read_text())["settings"] if args.recipe else None
    if not run(args.case.resolve(), output.resolve(), args.grass, args.itzi,
               configuration, args.viewer.resolve(), args.live_log):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
