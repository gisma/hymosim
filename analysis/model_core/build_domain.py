"""Build a reusable catchment package from the outlet delineation."""

import argparse
from dataclasses import dataclass
import json
import math
import re
from pathlib import Path
import tempfile
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from spec import cases
from station_management.storage import private_path

import numpy as np
from osgeo import gdal, ogr, osr

gdal.UseExceptions()
ogr.UseExceptions()

DATA = Path(__file__).resolve().parents[3] / "burgwaldhydro-data"
NODATA = -9999


def reference(epsg):
    crs = osr.SpatialReference()
    crs.ImportFromEPSG(epsg)
    crs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return crs


@dataclass(frozen=True)
class Grid:
    west: float
    south: float
    east: float
    north: float
    step: float
    epsg: int = 25832

    @property
    def bounds(self):
        return self.west, self.south, self.east, self.north

    @property
    def shape(self):
        return round((self.north - self.south) / self.step), round((self.east - self.west) / self.step)

    @property
    def transform(self):
        return self.west, self.step, 0, self.north, 0, -self.step

    @classmethod
    def enclosing(cls, geometry, step=10):
        west, east, south, north = geometry.GetEnvelope()
        return cls(math.floor(west / step) * step, math.floor(south / step) * step,
                   math.ceil(east / step) * step, math.ceil(north / step) * step, step)


def write_raster(path, grid, values, kind=gdal.GDT_Float32, nodata=NODATA):
    rows, columns = grid.shape
    raster = gdal.GetDriverByName("GTiff").Create(
        str(path), columns, rows, 1, kind, options=["COMPRESS=DEFLATE", "TILED=YES"]
    )
    raster.SetGeoTransform(grid.transform)
    raster.SetProjection(reference(grid.epsg).ExportToWkt())
    band = raster.GetRasterBand(1)
    band.SetNoDataValue(nodata)
    band.WriteArray(values)
    raster.FlushCache()


def raster_values(path, grid, method):
    return gdal.Warp(
        "", str(path), format="MEM", outputBounds=grid.bounds, dstSRS=f"EPSG:{grid.epsg}",
        xRes=grid.step, yRes=grid.step, resampleAlg=method, outputType=gdal.GDT_Float32,
        dstNodata=NODATA, errorThreshold=0,
    ).ReadAsArray()


def raster_mask(layer, grid):
    rows, columns = grid.shape
    raster = gdal.GetDriverByName("MEM").Create("", columns, rows, 1, gdal.GDT_Byte)
    raster.SetGeoTransform(grid.transform)
    raster.SetProjection(reference(grid.epsg).ExportToWkt())
    gdal.RasterizeLayer(raster, [1], layer, burn_values=[1])
    return raster.ReadAsArray().astype(bool)


def write_json(path, contents):
    path.write_text(json.dumps(contents, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def domain(data_dir, site, output):
    if private_path(data_dir, "stations.sqlite3").is_file():
        cases.may_prepare(data_dir, site)
    source = data_dir / "derived/catchments/delineation.gpkg"
    original = ogr.Open(str(source))
    basin = original.GetLayerByName("candidate_catchments")
    site_filter = "station_id = '" + site.replace("'", "''") + "'"
    basin.SetAttributeFilter(site_filter)
    feature = basin.GetNextFeature()
    if feature is None or basin.GetNextFeature() is not None:
        raise ValueError(f"Expected one candidate catchment for station {site}")
    geometry = feature.GetGeometryRef()
    grid = Grid.enclosing(geometry)
    mask = raster_mask(basin, grid)
    if not mask.any():
        raise ValueError("Empty catchment grid")
    area = int(mask.sum()) * grid.step ** 2
    if abs(area - geometry.GetArea()) > grid.step ** 2:
        raise ValueError("Raster mask area differs from the delineated catchment")

    terrain = data_dir / "static/terrain/dgm_1m.tif"
    land_cover = data_dir / "static/land_cover/corine_100m_reference.tif"
    streams = data_dir / "static/watercourses/osm_waterways.gpkg"
    sources = {
        "delineation": source, "hydraulic_terrain_source": terrain,
        "land_cover": land_cover, "watercourses": streams,
        "actual_land_use": data_dir / "static/land_use/alkis_land_use.gpkg",
        "canopy_height": data_dir / "static/vegetation/canopy_height_10m.tif",
        "canopy_cover": data_dir / "static/vegetation/canopy_cover_10m.tif",
    }
    for name in ("soil_groups", "field_capacity_1m", "available_field_capacity_1m"):
        sources[name] = data_dir / "static/soils" / f"{name}.gpkg"
    missing = [str(path) for path in sources.values() if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"Missing source layers: {', '.join(missing)}")

    elevation = raster_values(terrain, grid, "average")
    cover = raster_values(land_cover, grid, "near")
    for values, label in ((elevation, "terrain"), (cover, "CORINE")):
        if np.any(~np.isfinite(values[mask]) | (values[mask] == NODATA)):
            raise ValueError(f"Missing {label} in the active catchment")

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        package = Path(folder) / "package"
        package.mkdir()
        vector = ogr.GetDriverByName("GPKG").CreateDataSource(str(package / "domain.gpkg"))
        for name, target in (("candidate_catchments", "catchment"),
                             ("measurement_sites", "measurement_site"),
                             ("calculation_cells", "calculation_cell")):
            layer = original.GetLayerByName(name)
            layer.SetAttributeFilter(site_filter)
            if layer.GetFeatureCount() != 1:
                raise ValueError(f"Expected one {name} feature")
            vector.CopyLayer(layer, target)
        watercourses = ogr.Open(str(streams))
        lines = watercourses.GetLayerByName("lines")
        extent = ogr.CreateGeometryFromWkt(
            f"POLYGON (({grid.west} {grid.south}, {grid.east} {grid.south}, "
            f"{grid.east} {grid.north}, {grid.west} {grid.north}, {grid.west} {grid.south}))"
        )
        extent.AssignSpatialReference(reference(grid.epsg))
        extent.TransformTo(lines.GetSpatialRef())
        lines.SetSpatialFilter(extent)
        vector.CopyLayer(lines, "watercourses")
        vector = None
        write_raster(package / "terrain_m.tif", grid, elevation)
        write_raster(package / "catchment_mask.tif", grid, mask.astype(np.uint8), gdal.GDT_Byte, 0)
        write_raster(package / "corine.tif", grid, np.where(mask, cover, 0), gdal.GDT_UInt16, 0)
        write_json(package / "domain.json", {
            "schema_version": 1, "station_id": site, "watercourse": feature["watercourse"],
            "grid": vars(grid), "active_cells": int(mask.sum()), "grid_area_m2": area,
            "delineation_review": feature["review"], "coverage_open": bool(feature["coverage_open"]),
            "files": {"geometry": "domain.gpkg", "elevation_m": "terrain_m.tif",
                      "mask": "catchment_mask.tif", "corine": "corine.tif"},
            "sources": {key: str(path.relative_to(data_dir)) for key, path in sources.items()},
            "terrain_derivation": "10 m average of the original 1 m DGM, without hydrological conditioning",
            "land_cover_derivation": "Nearest source CORINE class on the package grid",
        })
        package.rename(output)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--station", default="101")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    identifier = re.sub(r"[^a-zA-Z0-9_-]+", "_", args.station).strip("_")
    if not identifier and args.output is None:
        parser.error("Provide an output path for this station identifier")
    path = args.output or args.data / "derived/domain" / identifier
    print(domain(args.data.resolve(), args.station, path.resolve()))


if __name__ == "__main__":
    main()
