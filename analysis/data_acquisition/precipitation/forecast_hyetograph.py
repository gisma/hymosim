"""Calculate public ICON-D2 catchment means from native triangle overlaps."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from netCDF4 import Dataset
import numpy as np
from osgeo import ogr, osr

from analysis.data_acquisition.precipitation import shared_weather

from hymosim.application import load as application_settings

DOMAINS = tuple((item["id"], item["name"], item["geometry"], item["layer"],
                 item["id_field"], item["identifier"])
                for item in application_settings().get("weather_domains", []))


def _crs(code):
    crs = osr.SpatialReference()
    crs.ImportFromEPSG(code)
    crs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return crs


def _triangles(folder, manifest, equal_area):
    polygons = []
    project = osr.CoordinateTransformation(_crs(4326), equal_area)
    with Dataset(shared_weather.payload(folder, manifest, "grid")) as grid:
        for x, y in zip(grid["vlon"][:], grid["vlat"][:]):
            ring = ogr.Geometry(ogr.wkbLinearRing)
            for lon, lat in zip(x, y):
                ring.AddPoint_2D(float(lon), float(lat))
            ring.CloseRings()
            triangle = ogr.Geometry(ogr.wkbPolygon)
            triangle.AddGeometry(ring)
            if triangle.Transform(project) != 0:
                raise ValueError("could not project the ICON-D2 triangle")
            polygons.append(triangle)
    return polygons


def _weights(data, filename, layer_name, id_field, identifier, equal_area, triangles):
    dataset = ogr.Open(str(data / "derived" / filename))
    if dataset is None:
        raise ValueError(f"catchment geometry unavailable for {identifier}")
    layer = dataset.GetLayerByName(layer_name)
    if layer is None:
        raise ValueError(f"catchment layer unavailable for {identifier}")
    geometries = [feature.GetGeometryRef().Clone() for feature in layer
                  if str(feature.GetField(id_field)) == identifier]
    if len(geometries) != 1:
        raise ValueError(f"expected one catchment for {identifier}")
    geometry = geometries[0]
    source_crs = layer.GetSpatialRef().Clone()
    source_crs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    if geometry.Transform(osr.CoordinateTransformation(source_crs, equal_area)) != 0:
        raise ValueError(f"could not project catchment {identifier}")
    area = geometry.GetArea()
    overlaps = np.asarray([geometry.Intersection(triangle).GetArea() if geometry.Intersects(triangle) else 0
                           for triangle in triangles])
    if area <= 0 or not np.isclose(overlaps.sum(), area, rtol=5e-7, atol=0):
        raise ValueError(f"ICON-D2 triangles do not cover catchment {identifier}")
    return overlaps / overlaps.sum()


def series(data, run):
    equal_area = _crs(3035)
    with TemporaryDirectory(prefix="burgwald-hyetograph-") as directory:
        folder = Path(directory) / "bundle"
        manifest = shared_weather.forecast_bundle(folder, run)
        triangles = _triangles(folder, manifest, equal_area)
        with Dataset(shared_weather.payload(folder, manifest, "data")) as source:
            bounds = source["interval_time_bounds"][:].tolist()
            depth = np.asarray(source["precipitation_depth"][:], dtype=np.float64)
        areas = []
        for key, name, filename, layer, id_field, identifier in DOMAINS:
            weights = _weights(data, filename, layer, id_field, identifier, equal_area, triangles)
            areas.append({"id": key, "name": name, "depth_mm": (depth @ weights).tolist()})
    return {"forecast_reference_time_utc": manifest["forecast_reference_time_utc"],
            "intervals": [[datetime.fromtimestamp(value, timezone.utc).isoformat() for value in bound]
                          for bound in bounds],
            "catchments": areas, "units": "mm"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--run", required=True)
    args = parser.parse_args()
    ogr.UseExceptions()
    osr.UseExceptions()
    print(json.dumps(series(args.data, args.run), allow_nan=False))


if __name__ == "__main__":
    main()
