"""Request validated weather bundles from the shared archive."""

from contextlib import contextmanager, ExitStack
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
import re
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import sleep
from threading import Thread

RAIN_UNITS = {"mm", "kg m**-2", "kg m-2"}

FORECAST_PRODUCT = "dwd.icon-d2-forecast"
FORECAST_LEADS = tuple(range(0, 48 * 60 + 1, 15))

ARCHIVE_ENV = "METEODOCK_ARCHIVE"
EXECUTABLE_ENV = "METEODOCK_CLI"
LEGACY_ARCHIVE_ENV = "BURGWALDHYDRO_METEO_ARCHIVE"
LEGACY_EXECUTABLE_ENV = "BURGWALDHYDRO_METEO_CLI"
PRODUCTS = {"stations": "dwd.stations-rs05", "radar": "dwd.radolan-yw", "icon_archive": "dwd.icon-d2"}
LEGACY_DOWNLOADS = {"stations", "radar", "icon-archive", "open-meteo"}
STEP = timedelta(minutes=5)


def archive_root():
    return os.environ.get(ARCHIVE_ENV) or os.environ.get(LEGACY_ARCHIVE_ENV)


def configured():
    return bool(archive_root())


def _command(action, *args):
    configured_archive = archive_root()
    if not configured_archive:
        raise ValueError("Configure METEODOCK_ARCHIVE before requesting weather data")
    archive = Path(configured_archive).expanduser().resolve()
    executable = os.environ.get(EXECUTABLE_ENV) or os.environ.get(LEGACY_EXECUTABLE_ENV) or "meteodock"
    command = [executable, action, "--archive", str(archive), *map(str, args)]
    if action == "ensure-observations":
        for attempt in range(25):
            with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as process:
                last_message = [""]
                def progress():
                    for line in process.stderr:
                        print(line.rstrip(), file=sys.stderr, flush=True)
                        last_message[0] = line.strip() or last_message[0]
                reader = Thread(target=progress)
                reader.start()
                try:
                    stdout = process.stdout.read()
                    code = process.wait()
                finally:
                    reader.join()
                result = subprocess.CompletedProcess(command, code, stdout, last_message[0])
            if result.returncode != 75 or attempt == 24:
                break
            sleep(5)
    else:
        result = subprocess.run(command, text=True, capture_output=True, check=False)
    if result.returncode:
        message = result.stderr.strip() or f"archive command failed ({result.returncode})"
        if result.returncode == 75:
            raise BlockingIOError(message)
        raise ValueError(message)
    return json.loads(result.stdout)


def catalogue():
    document = _command("catalog")
    if document.get("schema_version") != 1 or not isinstance(document.get("products"), dict):
        raise ValueError("Unsupported weather catalogue")
    return document


def export(product, output, *, cached_from=None, min_stations=0, min_quality=0, **selection):
    if cached_from is None:
        selectors = [part for key, value in selection.items() for part in ("--select", f"{key}={value}")]
        _command("export", product, "--output", output, *selectors)
    else:
        _command("ensure-observations", product, "--output", output, "--cached-from", cached_from,
                 "--start", selection["start"], "--end", selection["end"],
                 "--min-stations", min_stations, "--min-quality", min_quality)
    return read_bundle(output, product)


def read_bundle(output, product):
    """Validate the portable handoff; never open a provider's internal archive."""
    output = Path(output)
    path = output / "manifest.json"
    try:
        if path.is_symlink():
            raise ValueError("Bundle manifest must be a regular file")
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError("Invalid weather bundle manifest") from error
    if (not isinstance(manifest, dict) or type(manifest.get("schema_version")) is not int
            or manifest["schema_version"] != 1 or manifest.get("product") != product):
        raise ValueError(f"Unexpected manifest for {product}")
    files = manifest.get("files")
    if not isinstance(files, dict) or not files:
        raise ValueError("Weather bundle must declare payload files")
    for role, item in files.items():
        if not isinstance(role, str) or not role or not isinstance(item, dict):
            raise ValueError("Invalid weather bundle payload record")
        name, size, expected = item.get("path"), item.get("bytes"), item.get("sha256")
        if (not isinstance(name, str) or Path(name).name != name or name in ("", ".", "..", "manifest.json")
                or type(size) is not int or size < 0 or not isinstance(expected, str)
                or not re.fullmatch(r"[0-9a-f]{64}", expected)):
            raise ValueError("Invalid weather bundle payload metadata")
        payload = output / name
        try:
            if payload.is_symlink() or not payload.is_file() or payload.stat().st_size != size:
                raise ValueError(f"Invalid bundle payload {name}")
            digest = hashlib.sha256()
            with payload.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
        except OSError as error:
            raise ValueError(f"Cannot read bundle payload {name}") from error
        if digest.hexdigest() != expected:
            raise ValueError(f"Bundle checksum differs for {name}")
    return manifest


def forecast_status():
    return _command("forecast-status")


def forecast_bundle(output, run="latest"):
    """Read one complete ICON-D2 run for operational rainfall preparation."""
    manifest = export(FORECAST_PRODUCT, output, run=run)
    return _validate_forecast_bundle(output, manifest, run)


def read_forecast_bundle(output, run="latest"):
    """Validate an existing adapter export using the same single-run contract."""
    return _validate_forecast_bundle(Path(output), read_bundle(output, FORECAST_PRODUCT), run)


def _validate_forecast_bundle(output, manifest, run):
    try:
        return _forecast_contents(output, manifest, run)
    except (KeyError, TypeError, AttributeError, IndexError, OSError, RuntimeError) as error:
        raise ValueError(f"Invalid ICON-D2 forecast bundle metadata or payload: {error}") from error


def _forecast_contents(output, manifest, run):
    import numpy as np
    from netCDF4 import Dataset

    start = datetime.fromisoformat(manifest["forecast_reference_time_utc"])
    if run != "latest" and start != datetime.fromisoformat(run.replace("Z", "+00:00")):
        raise ValueError("ICON-D2 forecast model start differs from the request")
    samples = manifest["samples"]
    if (start.utcoffset() != timedelta(0) or start.hour % 3 or start.minute or start.second or start.microsecond
            or manifest.get("units") not in RAIN_UNITS or manifest["field"] != "TOT_PREC"
            or manifest["field_kind"] != "accum_since_start"
            or manifest["completeness"] != {"state": "complete", "required_leads": 193,
                                            "verified_leads": 193, "step_minutes": 15, "horizon_hours": 48}
            or [sample["lead_minutes"] for sample in samples] != list(FORECAST_LEADS)):
        raise ValueError("ICON-D2 forecast does not cover the complete 48-hour horizon")
    times = [start + timedelta(minutes=lead) for lead in FORECAST_LEADS]
    if any(datetime.fromisoformat(sample["valid_time_utc"]) != valid
           or datetime.fromisoformat(sample["provenance"]["run"]) != start
           or sample["provenance"]["step_minutes"] != lead
           for sample, valid, lead in zip(samples, times, FORECAST_LEADS)):
        raise ValueError("ICON-D2 forecast has inconsistent provenance or validity times")
    packing = []
    for sample in samples:
        value = sample["provenance"].get("grib", {}).get("packingError", 0)
        if type(value) not in (int, float) or not np.isfinite(value) or value < 0:
            raise ValueError("Invalid forecast GRIB packing tolerance")
        packing.append(value)
    tolerance = np.asarray(packing[1:]) + np.asarray(packing[:-1])
    if not {"data", "grid"} <= set(manifest["files"]):
        raise ValueError("Forecast bundle requires data and grid payload roles")
    stamps = np.array([time.timestamp() for time in times])
    with Dataset(payload(output, manifest, "data")) as data, Dataset(payload(output, manifest, "grid")) as grid:
        rain = data["precipitation_depth"][:].filled(np.nan)
        cumulative = data["TOT_PREC"][:].filled(np.nan)
        cells = np.asarray(grid["cell_index"][:])
        if (cells.ndim != 1 or not cells.size or not np.isfinite(cells).all()
                or (cells < 0).any() or not np.equal(cells, np.floor(cells)).all()
                or len(np.unique(cells)) != cells.size
                or cumulative.shape != (193, cells.size) or rain.shape != (192, cells.size)):
            raise ValueError("Forecast array dimensions or cell identifiers are inconsistent")
        differences = np.diff(cumulative, axis=0)
        if ((cumulative < 0).any() or (rain < 0).any()
                or (differences < -tolerance[:, None]).any()):
            raise ValueError("Forecast precipitation is negative or decreases beyond packing tolerance")
        if (data["precipitation_depth"].units != "mm" or data["TOT_PREC"].units != manifest["units"]
                or data["TOT_PREC"].kind != "accum_since_start"
                or data.forecast_reference_time_utc != start.isoformat()
                or data.uuidOfHGrid != grid.uuidOfHGrid or grid.uuidOfHGrid != manifest["grid"]["uuid"]
                or not np.array_equal(data["cell_index"][:], grid["cell_index"][:])
                or not np.array_equal(data["step"][:], FORECAST_LEADS)
                or data["valid_time"].units != "seconds since 1970-01-01 00:00:00 UTC"
                or data["interval_time_bounds"].units != data["valid_time"].units
                or not np.array_equal(data["valid_time"][:], stamps)
                or not np.array_equal(data["interval_time_bounds"][:], np.column_stack((stamps[:-1], stamps[1:])))
                or not np.isfinite(rain).all() or not np.isfinite(cumulative).all()
                or not np.array_equal(rain, np.maximum(np.diff(cumulative, axis=0), 0))):
            raise ValueError("ICON-D2 forecast payload differs from the validated single-run contract")
    return manifest


def payload(folder, manifest, role):
    return folder / manifest["files"][role]["path"]


def _utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def quarters(start, end):
    return sorted({stamp + timedelta(minutes=(-stamp.minute) % 15)
                   for stamp in (start + index * STEP for index in range(1, (end - start) // STEP + 1))})


def icon_slot(quarter):
    before = quarter - timedelta(microseconds=1)
    run = before.replace(hour=before.hour - before.hour % 3, minute=0, second=0, microsecond=0)
    return run, int((quarter - run).total_seconds() // 60)


@contextmanager
def inputs(source, start, end, *, cached_from=None, min_stations=0, min_quality=0):
    start, end = _utc(start), _utc(end)
    with TemporaryDirectory(prefix="burgwald-weather-") as directory:
        root = Path(directory)
        product = PRODUCTS[source]
        bundles = {}
        if source == "icon_archive":
            runs = {}
            for quarter in quarters(start, end):
                run, lead = icon_slot(quarter)
                selected = runs.setdefault(run, set())
                selected.add(lead)
                if lead > 15:
                    selected.add(lead - 15)
            for run, steps in runs.items():
                folder = root / run.strftime("%Y%m%dT%H%M")
                manifest = export(product, folder, field="TOT_PREC", run=run.isoformat(),
                                  lead_minutes=",".join(map(str, sorted(steps))))
                if (manifest.get("units") not in {"kg m**-2", "kg m-2", "mm"}
                        or manifest.get("field_kind") != "accum_since_start"
                        or manifest.get("forecast_reference_time_utc") != run.isoformat()
                        or [item["lead_minutes"] for item in manifest["samples"]] != sorted(steps)):
                    raise ValueError("ICON-D2 bundle does not describe the requested accumulated precipitation")
                bundles[run] = folder, manifest
        else:
            folder = root / "observations"
            manifest = export(product, folder, start=start.isoformat(), end=end.isoformat(),
                              cached_from=cached_from, min_stations=min_stations, min_quality=min_quality)
            if manifest.get("units") != "mm":
                raise ValueError("Weather observation depths must be in mm")
            bundles[source] = folder, manifest
        yield bundles


@contextmanager
def station_files(legacy, start, end):
    if configured():
        with inputs("stations", start, end) as bundles:
            yield bundles["stations"][0]
    else:
        yield legacy


def provenance(bundles):
    return [manifest for _, manifest in bundles.values()]


def revision(bundles):
    data = json.dumps(provenance(bundles), sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest()[:16]


def radar_records(folder, manifest, start, end):
    """Yield the native array, grid and interval lineage for each requested step."""
    import numpy as np
    from netCDF4 import Dataset

    samples = manifest["samples"]
    if len(samples) * STEP != end - start:
        raise ValueError("Incomplete radar bundle")
    with ExitStack() as stack:
        datasets = {}
        for index, sample in enumerate(samples):
            lower = start + index * STEP
            upper = lower + STEP
            if (datetime.fromisoformat(sample["interval_start_utc"]) != lower
                    or datetime.fromisoformat(sample["interval_end_utc"]) != upper):
                raise ValueError(f"Unexpected radar interval ending at {upper.isoformat()}")
            role = sample["file_role"]
            if role not in datasets:
                ds = stack.enter_context(Dataset(payload(folder, manifest, role)))
                x, y = np.asarray(ds["x"][:], float), np.asarray(ds["y"][:], float)
                if (len(x) < 2 or len(y) < 2 or not np.allclose(np.diff(x), 1000)
                        or not np.allclose(np.diff(y), -1000)
                        or ds["precipitation_depth"].units != "mm"):
                    raise ValueError(f"Unexpected RADOLAN grid or units in {role}")
                transform = (x[0] - 500, 1000, 0, y[0] + 500, 0, -1000)
                datasets[role] = ds, transform
            ds, transform = datasets[role]
            slot = sample["time_index"]
            if (ds["time"].units != "seconds since 1970-01-01 00:00:00 UTC"
                    or list(ds["time_bounds"][slot]) != [lower.timestamp(), upper.timestamp()]):
                raise ValueError("RADOLAN NetCDF time bounds disagree with its manifest")
            depth = ds["precipitation_depth"][slot].filled(np.nan)
            flags = ds["radar_flags"][slot]
            yield upper, depth, flags, transform, ds.projection, sample


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--forecast-output", type=Path, help="Export one validated ICON-D2 run to a new directory")
    parser.add_argument("--run", default="latest", help="Latest complete run or explicit UTC initialization")
    args = parser.parse_args()
    if args.forecast_output:
        result = forecast_bundle(args.forecast_output, args.run)
    else:
        result = catalogue()
        missing = set(PRODUCTS.values()) - result["products"].keys()
        if missing:
            raise SystemExit("Weather catalogue missing " + ", ".join(sorted(missing)))
    print(json.dumps(result, indent=2))
