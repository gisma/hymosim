"""Prepare full-cycle ICON-D2 effective rainfall for the existing Itzi adapter."""

import csv
from datetime import datetime, timedelta, timezone
import gzip
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from analysis.data_acquisition.precipitation import forecast_bundle, shared_weather
from analysis.data_acquisition.precipitation.event_fields import CaseGrid, utm32_to_lonlat, write_asc_gz
from analysis.modelling.forcing import green_ampt
from spec import cases


def prepare(data, case, bundle):
    data, bundle = Path(data), Path(bundle)
    cases.runnable(data, case)
    manifest = shared_weather.read_forecast_bundle(bundle)
    run = datetime.fromisoformat(manifest["forecast_reference_time_utc"])
    grid = CaseGrid(data, case)
    conductivity, drive, impervious, parameters = green_ampt.parameters(data, case, grid)
    fingerprint = hashlib.sha256()
    fingerprint.update(json.dumps({key:getattr(grid,key) for key in ("west","south","north","step","width","height")},sort_keys=True).encode())
    fingerprint.update(Path(green_ampt.__file__).read_bytes())
    for item in (conductivity, drive, impervious, grid.mask):
        fingerprint.update(item.tobytes())
    fingerprint.update(json.dumps(manifest, sort_keys=True).encode())
    fingerprint.update(json.dumps(parameters, sort_keys=True).encode())
    revision = fingerprint.hexdigest()
    event = run.strftime("%Y%m%dT%H%M") + "_" + (run+timedelta(hours=48)).strftime("%Y%m%dT%H%M")
    product = "icon_forecast-triangle-" + revision[:6] + "-archive-" + revision[6:22]
    target = cases.paths(data, case).events / event / product
    if (target / "product.json").is_file(): return event+"/"+product
    target.parent.mkdir(parents=True, exist_ok=True)
    longitude, latitude = utm32_to_lonlat(grid.x, grid.y)
    cumulative = np.zeros(len(grid.x))
    rows, gross_volume, net_volume = [], 0.0, 0.0
    with TemporaryDirectory(prefix=".effective-rain-", dir=target.parent) as temporary:
        staging = Path(temporary) / "product"; (staging / "frames").mkdir(parents=True)
        for index, (end, rain) in enumerate(forecast_bundle.series(bundle, longitude, latitude)):
            if index % 24 == 0:
                print(f"{case}: preparing forecast interval {index+1}/576", flush=True)
            effective, cumulative = green_ampt.effective_rain(rain, cumulative, conductivity, drive, impervious)
            name = f"rain_{index:03d}.asc.gz"
            write_asc_gz(staging / name, grid, grid.full(effective*12))
            with gzip.open(staging / "frames" / f"{index:03d}.f32.gz", "wb") as stream:
                stream.write(grid.full(effective).astype("<f4").tobytes())
            gross = float(rain.sum()*grid.cell_area/1000); volume = float(effective.sum()*grid.cell_area/1000)
            gross_volume += gross; net_volume += volume
            rows.append({"index":index, "start_utc":(end-timedelta(minutes=5)).isoformat(), "end_utc":end.isoformat(),
                         "file":name,"catchment_mean_mm":float(effective.mean()),"volume_m3":volume})
        if len(rows) != 576: raise ValueError("A complete 48-hour forcing must contain 576 five-minute intervals.")
        green_ampt.write_layers(staging / "infiltration", grid, (conductivity, drive, impervious), parameters)
        with (staging / "intervals.csv").open("w") as stream:
            writer=csv.DictWriter(stream,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
        (staging / "frames/layer.json").write_text(json.dumps({"times":[row["end_utc"] for row in rows],"unit":"mm / 5 min"}))
        document={"schema_version":2,"event":event,"product":product,"case":case,"source":"icon_forecast","method":"triangle",
                  "parameters":{},"start_utc":run.isoformat(),"end_utc":rows[-1]["end_utc"],"intervals":576,
                  "volume_m3":net_volume,"mean_depth_mm":net_volume/(grid.mask.sum()*grid.cell_area)*1000,
                  "created_utc":datetime.now(timezone.utc).isoformat(),"forecast_reference_time_utc":run.isoformat(),
                  "quantity_type":"forecast","data_visibility":"public","experimental":True,
                  "provenance":{"provider":"DWD ICON-D2 operational forecast, TOT_PREC","weather_bundle":manifest},
                  "infiltration":{**parameters,"gross_rain_m3":gross_volume,"effective_rain_m3":net_volume,
                                  "infiltrated_m3":gross_volume-net_volume,"parameter_revision":revision},
                  "temporal_disaggregation":"Native 15-minute depths uniformly distributed over three five-minute bins."}
        (staging / "product.json").write_text(json.dumps(document,allow_nan=False,indent=2))
        staging.rename(target)
    return event+"/"+product
