"""Prepare the hydraulic case of one Burgwald catchment (shared by Itzi and LISFLOOD-FP)."""

import argparse
import csv
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import shutil
import tempfile

import netCDF4
import numpy as np
from osgeo import gdal, ogr, osr

from analysis.data_acquisition.precipitation import shared_weather
from analysis.data_acquisition.precipitation.radolan_yw import (
    INTERVAL, RADAR_GRID, crop_window, event_records, radar_crs,
)
from analysis.model_core.build_domain import DATA, Grid, NODATA, raster_values, reference, write_json, write_raster
from analysis.model_core.case_layers import write_layers
from analysis.modelling.dynamic.itzi import atkis_inventory, outlet
from spec import cases

MANNING = {112: .09, 121: .12, 142: .04, 211: .04, 222: .05, 231: .04,
           311: .12, 312: .12, 313: .12, 324: .10}
MANNING_REFERENCE = "https://www.hec.usace.army.mil/confluence/rasdocs/r2dum/latest/developing-a-terrain-model-and-geospatial-layers/creating-land-cover-mannings-n-values-and-impervious-layers"


def polygon(points):
    ring = ogr.Geometry(ogr.wkbLinearRing)
    for x, y in (*points, points[0]):
        ring.AddPoint_2D(x, y)
    geom = ogr.Geometry(ogr.wkbPolygon)
    geom.AddGeometry(ring)
    return geom


def rectangle(west, south, east, north):
    return polygon([(west, south), (east, south), (east, north), (west, north)])


# Every catchment uses the same outlet condition: the outlet cell held at zero water depth (decided
# 30 Nov 2026). The open-edge variant below is kept for comparison runs only.
OPEN_EDGE_OUTLETS = False


def outlet_boundary(vectors, grid, mask, native_dem):
    """Open one boundary cell where the mapped watercourse leaves the catchment envelope.

    The calculation cell from the delineation lies on one side of the envelope (any of the four).
    The mapped reach of the same name must cross that side once within three cells of it. The
    cell at the crossing becomes the open boundary (code 2); a 1 m terrain check confirms that
    the ground falls outward across the side there.
    """
    point_feature = vectors.GetLayerByName("calculation_cell").GetNextFeature()
    point = point_feature.GetGeometryRef().Clone()
    x, y = point.GetX(), point.GetY()
    if not OPEN_EDGE_OUTLETS:
        return interior_outlet(x, y, grid, mask)
    try:
        edge = outlet.outlet_edge(x, y, grid.bounds, tolerance=grid.step)
    except ValueError:
        return interior_outlet(x, y, grid, mask)
    along = x if edge in ("south", "north") else y
    reach_name = point_feature["watercourse"]
    if not reach_name:
        raise ValueError("The calculation cell needs a mapped watercourse name")
    (x0, y0), (x1, y1) = outlet.edge_line(edge, grid.bounds, along, 3 * grid.step)
    side = ogr.CreateGeometryFromWkt(f"LINESTRING ({x0} {y0}, {x1} {y1})")
    target_crs = reference(grid.epsg)
    streams = vectors.GetLayerByName("watercourses")
    mapped = []
    for feature in streams:
        if feature["name"] != reach_name:
            continue
        reach = feature.GetGeometryRef().Clone()
        reach.TransformTo(target_crs)
        hit = side.Intersection(reach)
        if not hit.IsEmpty() and hit.GetGeometryName() == "POINT":
            mapped.append(hit.GetX() if edge in ("south", "north") else hit.GetY())
    mapped = sorted({round(crossing, 3) for crossing in mapped})
    if len(mapped) != 1:
        raise ValueError(f"Expected one mapped crossing at the {edge} boundary, found {len(mapped)}")
    crossing = mapped[0]
    cell = outlet.edge_cell(edge, grid.bounds, grid.step, crossing)
    if not any(mask[c] for c in outlet.neighbours_on_edge(edge, cell, mask.shape)):
        raise ValueError("The mapped boundary crossing is disconnected from the catchment mask")
    added = not bool(mask[cell])
    mask[cell] = True
    boundary = np.where(mask, 1, 0).astype(np.uint8)
    boundary[cell] = 2

    strip = Grid(*outlet.crossing_strip(edge, grid.bounds, grid.step, cell), 1)
    profile = raster_values(native_dem, strip, "near")
    if np.any(~np.isfinite(profile) | (profile == NODATA)):
        raise ValueError("Missing 1 m terrain at the downstream crossing")
    inside, outside = outlet.split_strip(profile, edge)
    upstream, downstream = float(inside.min()), float(outside.min())
    if downstream > upstream:
        raise ValueError(f"The 1 m terrain check does not support drainage across the {edge} side")
    extent = rectangle(*outlet.cell_bounds(grid.bounds, grid.step, cell))
    fixed = {"south": grid.south, "north": grid.north, "west": grid.west, "east": grid.east}[edge]
    return boundary, extent if added else None, {
        "edge": edge, "type": "open", "mapped_crossing": crossing, "edge_coordinate": fixed,
        "cell_row": int(cell[0]), "cell_column": int(cell[1]), "boundary_cell_added": added,
        "upstream_1m_minimum_m": upstream, "downstream_1m_minimum_m": downstream,
        "status": "terrain checked; field conveyance and structures remain unverified",
    }


def interior_outlet(x, y, grid, mask):
    """Outlet cell inside the grid: held at zero water depth.

    Most catchment envelopes extend beyond their outlet, so the outlet cell does not lie on a
    grid side, where the models place open boundaries. Both models can instead fix the water
    depth of one cell: Itzi 26.6 boundary type 4 sets the depth to the boundary value in every
    step (flow.pyx, solve_h) and books the removed water as boundary volume; LISFLOOD-FP takes a
    point boundary (P ... HFIX) at ground level. Water reaching the cell leaves the domain.
    """
    cell = (int((grid.north - y) // grid.step), int((x - grid.west) // grid.step))
    if not mask[cell]:
        raise ValueError("The calculation cell lies outside the catchment mask")
    boundary = np.where(mask, 1, 0).astype(np.uint8)
    boundary[cell] = 4
    return boundary, None, {
        "edge": "interior", "type": "fixed_depth", "depth_m": 0.0, "x": x, "y": y,
        "cell_row": int(cell[0]), "cell_column": int(cell[1]), "boundary_cell_added": False,
        "status": "outlet cell held at zero water depth (Itzi boundary type 4, LISFLOOD-FP point HFIX at "
                  "ground level); field conveyance and structures remain unverified",
    }


def native_transform(window):
    row, col = window
    return RADAR_GRID[0] + col.start * 1000, 1000, 0, RADAR_GRID[3] - row.start * 1000, 0, -1000


def native_area_weights(transform, shape, grid, active_area, crs=None):
    transformer = osr.CoordinateTransformation(crs or radar_crs(), reference(grid.epsg))
    weights = np.zeros(shape)
    for row, column in np.ndindex(shape):
        west = transform[0] + column * 1000
        north = transform[3] - row * 1000
        cell = rectangle(west, north - 1000, west + 1000, north)
        cell.Segmentize(100)
        cell.Transform(transformer)
        if active_area.Intersects(cell):
            weights[row, column] = active_area.Intersection(cell).GetArea()
    if not np.isclose(weights.sum(), active_area.GetArea(), atol=1.0, rtol=0):
        raise ValueError("The native radar crop does not cover the hydraulic mask")
    return weights


def rain_writer(path, shape, transform, crs=None):
    rows, columns = shape
    dataset = netCDF4.Dataset(path, "w")
    dataset.Conventions = "CF-1.8"
    dataset.source = "DWD RADOLAN YW"
    dataset.createDimension("time", None)
    dataset.createDimension("bounds", 2)
    dataset.createDimension("y", rows)
    dataset.createDimension("x", columns)
    for axis, start, step, size in (("x", transform[0], 1000, columns), ("y", transform[3], -1000, rows)):
        coordinate = dataset.createVariable(axis, "f8", (axis,))
        coordinate.standard_name = f"projection_{axis}_coordinate"
        coordinate.units = "m"
        coordinate[:] = start + step * (np.arange(size) + .5)
    time = dataset.createVariable("time", "i8", ("time",))
    time.standard_name = "time"
    time.units = "seconds since 1970-01-01 00:00:00 UTC"
    time.bounds = "time_bounds"
    dataset.createVariable("time_bounds", "i8", ("time", "bounds"))
    projection = dataset.createVariable("polar_stereographic", "i4")
    projection.grid_mapping_name = "polar_stereographic"
    projection.latitude_of_projection_origin = 90.
    projection.straight_vertical_longitude_from_pole = 10.
    projection.standard_parallel = 60.
    if crs is None:
        projection.earth_radius = 6370040.
    else:
        projection.semi_major_axis = crs.GetSemiMajor()
        projection.semi_minor_axis = crs.GetSemiMinor()
        projection.false_easting = crs.GetProjParm("false_easting")
        projection.false_northing = crs.GetProjParm("false_northing")
    projection.crs_wkt = (crs or radar_crs()).ExportToWkt()
    depth = dataset.createVariable("precipitation_depth", "f4", ("time", "y", "x"),
                                   zlib=True, fill_value=NODATA)
    depth.units = "mm"
    depth.cell_methods = "time: sum"
    depth.grid_mapping = "polar_stereographic"
    depth.ancillary_variables = "radar_flags"
    flags = dataset.createVariable("radar_flags", "u1", ("time", "y", "x"), zlib=True)
    flags.flag_masks = np.array([1, 2, 4, 8], dtype="uint8")
    flags.flag_meanings = "secondary missing negative clutter"
    return dataset


def regrid_depth(depth, transform, grid, crs=None):
    rows, columns = depth.shape
    source = gdal.GetDriverByName("MEM").Create("", columns, rows, 1, gdal.GDT_Float32)
    source.SetGeoTransform(transform)
    source.SetProjection((crs or radar_crs()).ExportToWkt())
    band = source.GetRasterBand(1)
    band.SetNoDataValue(NODATA)
    band.WriteArray(np.where(np.isfinite(depth), depth, NODATA))
    return gdal.Warp(
        "", source, format="MEM", dstSRS=f"EPSG:{grid.epsg}", outputBounds=grid.bounds,
        xRes=grid.step, yRes=grid.step, resampleAlg="average", dstNodata=NODATA, errorThreshold=0,
    ).ReadAsArray()


def timestamp(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def configuration(path, start, end, precipitation):
    path.write_text(
        f"""[time]
start_time = {timestamp(start)[:16]}
end_time = {timestamp(end)[:16]}
record_step = 00:05:00

[input]
dem = elevation
friction = manning
water_depth = initial_depth
bctype = boundary
rain = {precipitation}

[output]
prefix = pilot
values = water_depth,mean_boundary_flow

[statistics]
stats_file = water_balance.csv

[options]
cfl = 0.4
dtmax = 0.25
""", encoding="ascii"
    )


def _event_frames(archives, grid, start, end, stack, event):
    if not shared_weather.configured():
        window = crop_window(grid)
        for stamp, depth, flags, archive, member in event_records(archives, start, end, window):
            yield stamp, depth, flags, archive, member, "radolan-900", native_transform(window), None
        return

    bundles = stack.enter_context(shared_weather.inputs("radar", start, end))
    folder, manifest = bundles["radar"]
    write_json(event / "weather_manifest.json", manifest)
    cuts = {}
    for stamp, depth, flags, transform, projection, sample in shared_weather.radar_records(folder, manifest, start, end):
        role = sample["file_role"]
        if role not in cuts:
            crs = None
            if role == "radolan-900":
                window = crop_window(grid)
            else:
                crs = osr.SpatialReference()
                if crs.ImportFromProj4(projection) != 0:
                    raise ValueError(f"Cannot read RADOLAN projection {role}")
                crs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
                converter = osr.CoordinateTransformation(reference(grid.epsg), crs)
                corners = [converter.TransformPoint(x, y)[:2]
                           for x in (grid.west, grid.east) for y in (grid.south, grid.north)]
                x, y = np.asarray(corners).T
                col = np.floor((x - transform[0]) / 1000).astype(int)
                row = np.floor((transform[3] - y) / 1000).astype(int)
                window = (slice(max(0, row.min() - 1), min(depth.shape[0], row.max() + 2)),
                          slice(max(0, col.min() - 1), min(depth.shape[1], col.max() + 2)))
            rows, cols = window
            cropped = (transform[0] + cols.start * 1000, 1000, 0,
                       transform[3] - rows.start * 1000, 0, -1000)
            cuts[role] = window, cropped, crs
        window, cropped, crs = cuts[role]
        record = sample["provenance"]
        yield stamp, depth[window], flags[window], record["file"], record["member"], role, cropped, crs


def event_forcing(folder, archives, grid, mask, geometry, start, end):
    event = folder / "event"
    event.mkdir()
    summaries, outputs = [], {}
    with ExitStack() as stack:
        frames = _event_frames(archives, grid, start, end, stack, event)
        for index, (stamp, depth, flags, archive, member, role, transform, crs) in enumerate(frames):
            if role not in outputs:
                name = "precipitation_depth.nc" if not outputs else f"precipitation_depth-{role}.nc"
                weights = native_area_weights(transform, depth.shape, grid, geometry, crs)
                nc = stack.enter_context(rain_writer(event / name, depth.shape, transform, crs))
                outputs[role] = weights, nc
            weights, nc = outputs[role]
            slot = len(nc.dimensions["time"])
            if np.any(~np.isfinite(depth[weights > 0])):
                raise ValueError(f"YW has missing or flagged data in the domain at {stamp.isoformat()}")
            mapped = regrid_depth(depth, transform, grid, crs)
            if np.any(~np.isfinite(mapped[mask]) | (mapped[mask] < 0)):
                raise ValueError(f"Model grid has missing precipitation at {stamp.isoformat()}")
            native_volume = float(np.sum(depth[weights > 0] * weights[weights > 0]) / 1000)
            model_volume = float(np.sum(mapped[mask], dtype=np.float64) * grid.step**2 / 1000)
            tolerance = max(0.05, 0.005 * native_volume)
            if abs(native_volume - model_volume) > tolerance:
                raise ValueError(
                    f"Regridding rain at {stamp.isoformat()} changes {native_volume:.3f} to "
                    f"{model_volume:.3f} m3 (tolerance {tolerance:.3f} m3)"
                )
            nc["time"][slot] = int(stamp.timestamp())
            nc["time_bounds"][slot] = [int((stamp - INTERVAL).timestamp()), int(stamp.timestamp())]
            nc["precipitation_depth"][slot] = np.where(np.isfinite(depth), depth, NODATA)
            nc["radar_flags"][slot] = flags
            name = f"rain_{index:03d}"
            write_raster(event / f"{name}.tif", grid, np.where(mask, mapped * 12, NODATA))
            summaries.append({
                "map": name, "start_utc": (stamp - INTERVAL).isoformat(),
                "end_utc": stamp.isoformat(), "native_m3": native_volume,
                "model_m3": model_volume, "archive": archive, "member": member,
            })
    if len(summaries) * INTERVAL != end - start:
        raise ValueError("Incomplete rain time series")
    with (event / "intervals.csv").open("w", newline="", encoding="ascii") as stream:
        writer = csv.DictWriter(stream, fieldnames=summaries[0])
        writer.writeheader()
        writer.writerows(summaries)
    (event / "register.txt").write_text("".join(
        f"{row['map']}|{timestamp(datetime.fromisoformat(row['start_utc']))}|"
        f"{timestamp(datetime.fromisoformat(row['end_utc']))}\n" for row in summaries
    ), encoding="ascii")
    return {
        "start_utc": start.isoformat(), "end_utc": end.isoformat(), "intervals": len(summaries),
        "native_volume_m3": sum(row["native_m3"] for row in summaries),
        "model_volume_m3": sum(row["model_m3"] for row in summaries),
        "maximum_interval_difference_m3": max(abs(row["native_m3"] - row["model_m3"]) for row in summaries),
        "native_pixel_m": 1000, "rate_unit": "mm/h",
        "status": "forcing prepared; field infiltration and initial conditions are required before an event run",
    }


def prepare(data, station, start, end, output):
    cases.may_prepare(data, station)   # open review flags need the project lead's release
    domain = cases.paths(data, cases.case_name(station)).domain
    manifest = json.loads((domain / "domain.json").read_text(encoding="utf-8"))
    if manifest["coverage_open"]:
        raise ValueError(f"The delineation of station {station} has open terrain coverage")
    grid = Grid(**manifest["grid"])
    mask = gdal.Open(str(domain / "catchment_mask.tif")).ReadAsArray() == 1
    vectors = ogr.Open(str(domain / "domain.gpkg"))
    native_dem = data / manifest["sources"]["hydraulic_terrain_source"]
    boundary, extra_cell, outlet_info = outlet_boundary(vectors, grid, mask, native_dem)
    feature = vectors.GetLayerByName("catchment").GetNextFeature()
    geometry = feature.GetGeometryRef().Clone()
    if extra_cell is not None:
        geometry = geometry.Union(extra_cell)
    if abs(geometry.GetArea() - mask.sum() * grid.step**2) > 1:
        raise ValueError("The hydraulic geometry and active grid differ in area")
    cover = raster_values(data / manifest["sources"]["land_cover"], grid, "near")
    if not set(np.unique(cover[mask])).issubset(MANNING):
        raise ValueError(f"No Manning coefficient for classes {set(np.unique(cover[mask])) - MANNING.keys()}")
    manning = np.full(grid.shape, NODATA, dtype=np.float32)
    for code, coefficient in MANNING.items():
        manning[mask & (cover == code)] = coefficient

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        case = Path(folder) / "case"
        case.mkdir()
        shutil.copyfile(domain / "terrain_m.tif", case / "elevation.tif")
        write_raster(case / "mask.tif", grid, mask.astype(np.uint8), gdal.GDT_Byte, 0)
        write_raster(case / "boundary.tif", grid, boundary, gdal.GDT_Byte, 0)
        write_raster(case / "boundary_value.tif", grid, np.where(mask, 0, NODATA))   # depth at type-4 cells
        write_raster(case / "manning.tif", grid, manning)
        write_raster(case / "initial_depth.tif", grid, np.where(mask, 0, NODATA))
        if (data / atkis_inventory.SOURCE).is_file():
            atkis_inventory.publish(data, domain, case)
        event = event_forcing(case, data / "raw/dwd/radolan/yw", grid, mask, geometry, start, end)
        write_layers(case, {**vars(grid)}, {
            "elevation": gdal.Open(str(case / "elevation.tif")).ReadAsArray(),
            "mask": mask.astype(np.float32), "manning": manning, "boundary": boundary.astype(np.float32),
        })

        synthetic = case / "synthetic"
        synthetic.mkdir()
        test_start = datetime(2000, 1, 1, tzinfo=timezone.utc)
        test_end = test_start + timedelta(hours=1)
        write_raster(synthetic / "rain_pulse.tif", grid, np.where(mask, 20, NODATA))
        write_raster(synthetic / "rain_zero.tif", grid, np.where(mask, 0, NODATA))
        (synthetic / "register.txt").write_text(
            "rain_pulse|2000-01-01 00:00:00|2000-01-01 00:30:00\n"
            "rain_zero|2000-01-01 00:30:00|2000-01-01 01:00:00\n", encoding="ascii"
        )
        configuration(synthetic / "itzi.ini", test_start, test_end, "precipitation")
        write_json(case / "case.json", {
            "schema_version": 1, "station_id": manifest["station_id"], "domain": str(domain.relative_to(data)),
            "release": cases.releases(data).get(manifest["station_id"]),
            "itzi_version": "26.6", "grid": vars(grid), "active_cells": int(mask.sum()),
            "boundary": outlet_info, "manning": {"corine_values": MANNING, "reference": MANNING_REFERENCE,
                                            "status": "unadjusted working values by analogous land cover"},
            "synthetic": {"expected_rain_m3": float(mask.sum() * grid.step**2 * .010),
                          "initial_depth_m": 0, "infiltration_mm_h": 0, "rain_rate_mm_h": 20,
                          "rain_duration_minutes": 30, "dry_duration_minutes": 30},
            "event": event,
        })
        case.rename(output)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--station", default="101", help="station_id of the catchment, e.g. 108")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--start", default="2026-10-08T04:25:00+00:00")
    parser.add_argument("--end", default="2026-10-08T10:25:00+00:00")
    args = parser.parse_args()
    data = args.data.resolve()
    output = args.output or cases.paths(data, cases.case_name(args.station)).case
    print(prepare(data, args.station, datetime.fromisoformat(args.start),
                  datetime.fromisoformat(args.end), output.resolve()))


if __name__ == "__main__":
    main()
