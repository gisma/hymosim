"""Run queued Burgwaldhydro jobs in the separate analysis environment."""

import argparse
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from analysis.data_acquisition.precipitation import shared_weather
from spec import cases
from spec.job_protocol import jobs, now, store
from spec.task_protocol import tasks

ROOT = Path(__file__).resolve().parents[2]
from hymosim.application import data_root

DATA = data_root()


def execute(command, folder, lock):
    with (folder / "worker.log").open("w", encoding="utf-8") as log:
        with subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                              start_new_session=True, pass_fds=(lock.fileno(),)) as process:
            while process.poll() is None:
                if (folder / "cancel.request").is_file():
                    try:
                        os.killpg(process.pid, signal.SIGTERM)
                        process.wait(timeout=5)
                    except ProcessLookupError:
                        pass
                    except subprocess.TimeoutExpired:
                        os.killpg(process.pid, signal.SIGKILL)
                        process.wait()
                    return None
                time.sleep(.5)
            return process.returncode


def process_task(data, rscript="Rscript"):
    """Run a queued task or mark an abandoned task as failed."""
    queue = data / "tasks"
    for record in reversed(tasks(queue)):
        if record["status"] not in ("queued", "running"):
            continue
        folder = queue / record["id"]
        with (folder / "worker.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                continue
            status = folder / "status.json"
            item = json.loads(status.read_text())
            if item["status"] == "running":
                message = "The worker stopped while this data task was active. Submit it again to retry."
                store(status, {**item, "status": "failed", "updated_at": now(), "message": message})
                return True
            if item["status"] != "queued":
                continue
            try:
                if item["task"] == "build_event":
                    cases.runnable(data, item["params"]["case"])
                elif item["task"] == "prepare_catchment":
                    cases.may_prepare(data, item["params"]["station"])
            except (OSError, ValueError) as error:
                store(status, {**item, "status": "failed", "updated_at": now(), "message": str(error)})
                return True
            item.update(status="running", updated_at=now())
            store(status, item)
            env = {**os.environ, "BURGWALDHYDRO_DATA": str(data)}
            code = 0
            with (folder / "task.log").open("w", encoding="utf-8") as log:
                for command in item["commands"]:
                    if (shared_weather.configured() and len(command) >= 3
                            and command[1] == "analysis/data_acquisition/retrieve.R"
                            and command[2] in shared_weather.LEGACY_DOWNLOADS):
                        if item["task"] == "sync_icon_archive":
                            command = ["{python}", "-B", "-m", "analysis.data_acquisition.precipitation.shared_weather"]
                        else:
                            log.write("Using the shared weather archive for the queued event.\n")
                            continue
                    resolved = [sys.executable if part == "{python}" else str(data) if part == "{data}"
                                else rscript if part == "Rscript" else part for part in command]
                    log.write("$ " + " ".join(resolved) + "\n")
                    log.flush()
                    try:
                        code = subprocess.run(resolved, cwd=ROOT, env=env, stdout=log,
                                              stderr=subprocess.STDOUT, pass_fds=(lock.fileno(),)).returncode
                    except OSError as error:
                        log.write(f"{error}\n")
                        code = 127
                    if code:
                        break
            item.update(status="completed" if code == 0 else "failed", exit_code=code, updated_at=now())
            store(status, item)
            return True
    return False


def process_one(data, grass, itzi, gis_python="/usr/bin/python3"):
    queue = data / "jobs"
    for candidate in reversed(list(jobs(queue))):
        if candidate["status"] not in ("queued", "running"):
            continue
        folder = queue / candidate["id"]
        with (folder / "worker.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                continue
            status = folder / "status.json"
            job = json.loads(status.read_text())
            if job["status"] not in ("queued", "running"):
                continue
            if (folder / "cancel.request").is_file():
                store(status, {**job, "status": "cancelled", "updated_at": now()})
                return True
            result_path = folder / "result"
            if job["status"] == "running" and not (result_path / "summary.json").is_file():
                # A run still marked running belonged to a worker that was stopped; its model process
                # may still be alive. Do not start it a second time: mark it and let the user restart it.
                store(status, {**job, "status": "interrupted", "updated_at": now(),
                               "message": "The worker was restarted while this run was active. Start it again."})
                return True
            job.update(status="running", updated_at=now())
            store(status, job)
            if (job.get("settings") or {}).get("model", "itzi") != "itzi":
                store(status, {**job, "status": "failed", "updated_at": now(),
                               "message": "Only Itzi runs are executed; LISFLOOD-FP was removed on 1 Dec 2026."})
                return True
            try:
                case = job.get("case", cases.DEFAULT_CASE)
                summary = result_path / "summary.json"
                code = 0
                if not summary.is_file():
                    where = cases.runnable(data, case)
                    command = [sys.executable, "-B", "-m", "analysis.modelling.dynamic.itzi.run_pilot",
                               "--case", str(where.case), "--output", str(result_path),
                               "--viewer", str(where.viewer), "--live-log", str(folder / "model.log"),
                               "--grass", grass, "--itzi", itzi]
                    if job.get("settings"):
                        command.extend(("--recipe", str(status)))
                    code = execute(command, folder, lock)
                if code is None:
                    job.update(status="cancelled")
                elif summary.is_file():
                    result = json.loads(summary.read_text(encoding="utf-8"))
                    if ((result_path / "depth_times.txt").is_file() and
                        not (result_path / "run_rain/layer.json").is_file()):
                        subprocess.run([gis_python, "-B", "-m", "analysis.run_control.time_layers",
                                        "--output", str(result_path)], cwd=ROOT, check=True)
                    check = result_path / "rainfall_check.json"
                    if ((result_path / "run_rain/layer.json").is_file() and
                            not (result_path / "run_rain_hourly/layer.json").is_file()):
                        try:
                            subprocess.run([gis_python, "-B", "-m", "analysis.run_control.display_layers",
                                            "--data", str(data), "--run", job["id"]], cwd=ROOT, check=True)
                        except (OSError, subprocess.CalledProcessError) as error:
                            # Missing retrospective provenance must not erase the
                            # hydraulic result or invent a gross/infiltration map.
                            print(f"Display layers unavailable for {job['id']}: {error}", flush=True)
                    if (result_path / "run_rain/layer.json").is_file() and not check.is_file():
                        subprocess.run([gis_python, "-B", "-m", "analysis.run_control.rainfall_checks",
                                        "--data", str(data), "--output", str(result_path)],
                                       cwd=ROOT, check=True)
                    if ((result_path / "water_depth/layer.json").is_file() and
                            not (result_path / "results.nc").is_file()):
                        try:
                            subprocess.run([gis_python, "-B", "-m", "analysis.run_control.export_netcdf",
                                            "--data", str(data), "--output", str(result_path)], cwd=ROOT,
                                           check=True)
                        except (OSError, subprocess.CalledProcessError) as error:
                            job["result"] = result
                            raise ValueError(f"NetCDF export failed: {error}") from error
                        if not (result_path / "results.nc").is_file():
                            job["result"] = result
                            raise ValueError("NetCDF export finished without results.nc")
                    forcing_passed = not check.is_file() or json.loads(check.read_text())["passed"]
                    no_outflow = not (result.get("outflow_m3") or 0) > 0
                    if job.get("operational") and (result.get("expected_rain_m3") or 0) <= result.get("tolerance_m3", 1):
                        no_outflow = False  # Dry/fully infiltrated forecasts need no positive outlet flow.
                    job.update(status="completed" if result["passed"] and forcing_passed and not no_outflow
                               else "review", result=result)
                    if no_outflow:   # a closed budget with zero outflow hides a broken outlet (30 Nov 2026)
                        job["message"] = "No water left the outlet during the run; check the outlet before using it."
                else:
                    job.update(status="failed", message=f"Analysis exited with status {code}")
            except (OSError, ValueError, subprocess.CalledProcessError) as error:
                job.update(status="failed", message=str(error))
            job["updated_at"] = now()
            store(status, job)
            return True
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--grass", default="grass")
    parser.add_argument("--itzi", default="itzi")
    parser.add_argument("--gis-python", default="/usr/bin/python3")
    parser.add_argument("--rscript", default="Rscript")
    parser.add_argument("--watch", action="store_true")
    args = parser.parse_args()
    from station_management.storage import workspace_lock
    with workspace_lock(args.data):
        while True:
            if args.watch:
                from analysis.run_control.operational import schedule
                try:
                    schedule(args.data.resolve())
                except (OSError, ValueError) as error:
                    print(f"Operational forecast scheduling: {error}", flush=True)
            processed = process_task(args.data.resolve(), args.rscript)
            processed = process_one(args.data.resolve(), args.grass, args.itzi, args.gis_python) or processed
            if not args.watch:
                break
            if not processed:
                time.sleep(2)


if __name__ == "__main__":
    main()
