"""Publish a read-only map and data summary for the local web workspace."""

import argparse
import csv
import json
from pathlib import Path

from osgeo import gdal, ogr
import numpy as np

from analysis.data_acquisition.precipitation import shared_weather
from analysis.model_core.build_domain import DATA, Grid, reference
from spec import cases
from spec.cases import DEFAULT_CASE
from spec.job_protocol import store


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def feature_shape(geom, simplify=0):
    geometry = geom.Clone()
    geometry.TransformTo(reference(25832))
    geometry.FlattenTo2D()
    if simplify:
        geometry = geometry.SimplifyPreserveTopology(simplify)
    return json.loads(geometry.ExportToJson())


def terrain_image(path, raster):
    data = gdal.Open(str(raster)).ReadAsArray()
    north, east = np.gradient(data)
    shade = np.clip((north - east) / 8, -.25, .20)
    height = (data - np.min(data)) / np.ptp(data)
    grey = 235 - 58 * height + shade * 125
    channels = np.stack([grey, grey, grey])
    source = gdal.GetDriverByName("MEM").Create("", data.shape[1], data.shape[0], 3, gdal.GDT_Byte)
    source.WriteArray(np.clip(channels, 0, 255).astype(np.uint8))
    gdal.GetDriverByName("PNG").CreateCopy(str(path), source)


def rows(path):
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def publish(data, case_id=DEFAULT_CASE):
    where = cases.paths(data, case_id)
    input_dir, case_dir = where.domain, where.case
    domain = read_json(input_dir / "domain.json")
    case = read_json(case_dir / "case.json")
    grid = Grid(**domain["grid"])
    vectors = ogr.Open(str(input_dir / "domain.gpkg"))
    basin = vectors.GetLayerByName("catchment").GetNextFeature()
    station = vectors.GetLayerByName("measurement_site").GetNextFeature()
    computation = vectors.GetLayerByName("calculation_cell").GetNextFeature()
    rivers = vectors.GetLayerByName("watercourses")
    stream_shapes = [
        feature_shape(feature.GetGeometryRef(), 8) for feature in rivers
        if feature.GetGeometryRef() and feature["waterway"] in {"river", "stream", "canal", "drain", "ditch"}
    ]
    event_rows = rows(case_dir / "event/intervals.csv")
    if shared_weather.configured():
        stations = rows(where.viewer / "station_inputs/intervals.csv")
        products = [{"label": label, "interval_minutes": 5, "count": len(intervals),
                     "expected": len(event_rows)}
                    for label, intervals in (("RADOLAN YW (case event)", event_rows),
                                             ("DWD stations (case event)", stations))]
        coverage_period = {"start": event_rows[0]["start_utc"], "end": event_rows[-1]["end_utc"]}
    else:
        radar = data / "raw/dwd/radolan"
        products = []
        for product, minutes in (("rw", 60), ("yw", 5)):
            daily = rows(next((radar / product).glob("coverage_2025-11-28_2026-11-28.csv")))
            live = rows(next((radar / product).glob("live_coverage_2025-11-28_2026-11-28.csv")))
            slots = 1440 // minutes
            products.append({"label": "RADOLAN " + product.upper(), "interval_minutes": minutes,
                             "count": sum(r["downloaded"] == "TRUE" for r in daily) * slots +
                                      sum(r["downloaded"] == "TRUE" for r in live),
                             "expected": len(daily) * slots})
        stations = rows(data / "observations/dwd_stations_5min/2025-11-28_2026-11-28/coverage.csv")
        products.append({"label": "DWD stations", "interval_minutes": 5,
                         "count": sum(int(r["valid_values"]) for r in stations),
                         "expected": sum(int(r["expected_intervals"]) for r in stations)})
        coverage_period = {"start": "2025-11-28", "end": "2026-11-28"}
        products.append({"label": "NOAA CMORPH", "interval_minutes": 60,
                         "count": sum(r["downloaded"] == "TRUE" for r in rows(
                             data / "raw/noaa/cmorph_hourly/coverage_2025-11-28_2026-11-28.csv")),
                         "expected": 8760})
    period = [{**item, "average_depth_mm": float(item["native_m3"]) * 1000 /
               (case["active_cells"] * grid.step**2)}
              for item in event_rows]
    output = where.web
    output.mkdir(parents=True, exist_ok=True)
    terrain_image(output / "terrain.png", input_dir / "terrain_m.tif")
    store(output / "workspace.json", {
        "case": case, "catchment": {"name": domain["watercourse"], "station": domain["station_id"],
                                    "area_km2": domain["grid_area_m2"] / 1e6,
                                    "resolution_m": grid.step},
        "coverage_period": coverage_period,
        "products": products, "rain": period,
        "map": {"bounds": grid.bounds, "crs": "EPSG:25832",
                "catchment": feature_shape(basin.GetGeometryRef(), 10), "streams": stream_shapes,
                "station": feature_shape(station.GetGeometryRef()),
                "cell": feature_shape(computation.GetGeometryRef())},
    })
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--case", default=DEFAULT_CASE, help="hydraulic case, e.g. station_108")
    options = parser.parse_args()
    print(publish(options.data.resolve(), options.case))
