"""Test independently known radar values and verify the prepared pilot artifacts."""

import argparse
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import unittest

import netCDF4
import numpy as np
from osgeo import gdal, ogr

from analysis.data_acquisition.precipitation.radolan_yw import decode
from analysis.model_core.build_domain import DATA, Grid
from analysis.modelling.dynamic.itzi.outlet import outlet_cell
from analysis.modelling.dynamic.itzi.run_pilot import balance
from spec import cases


class BinaryYwTest(unittest.TestCase):
    def test_known_timestamp_orientation_scale_and_flags(self):
        header = b"YW081030100000126BY1620060PR E-02INT   5GP 900x 900"
        payload = np.zeros((900, 900), dtype="<u2")
        payload[0, :4] = [75, 0x1000 | 31, 0x2000, 0x8000 | 18]
        payload[-1, 0] = 120
        stamp, depth, flags = decode(header + b"\x03" + payload.tobytes())
        self.assertEqual(stamp, datetime(2026, 1, 8, 10, 30, tzinfo=timezone.utc))
        self.assertAlmostEqual(float(depth[0, 0]), 1.2, places=6)
        np.testing.assert_allclose(depth[-1, :2], [.75, .31], rtol=1e-6)
        np.testing.assert_array_equal(flags[-1, :4], [0, 1, 2, 8])
        self.assertTrue(np.all(np.isnan(depth[-1, 2:4])))

    def test_rejects_truncated_member(self):
        with self.assertRaisesRegex(ValueError, "payload length"):
            decode(b"YW081030100000126PR E-02INT   5GP 900x 900\x03\x00")


def check_files(data, require_run, station="101"):
    where = cases.paths(data, cases.case_name(station))
    domain, case = where.domain, where.case
    data_manifest = json.loads((domain / "domain.json").read_text(encoding="utf-8"))
    run_manifest = json.loads((case / "case.json").read_text(encoding="utf-8"))
    grid = Grid(**data_manifest["grid"])
    domain_mask = gdal.Open(str(domain / "catchment_mask.tif")).ReadAsArray() == 1
    model_mask = gdal.Open(str(case / "mask.tif")).ReadAsArray() == 1
    assert domain_mask.sum() == data_manifest["active_cells"]
    assert model_mask.sum() == run_manifest["active_cells"]
    assert np.all(model_mask[domain_mask])
    assert model_mask.sum() - domain_mask.sum() == run_manifest["boundary"]["boundary_cell_added"]
    layer = ogr.Open(str(domain / "domain.gpkg"))
    point = layer.GetLayerByName("measurement_site").GetNextFeature()
    original = ogr.Open(str(data / "static/monitoring_network/planned_stations.gpkg"))
    inventory = original.GetLayerByName("planned_stations")
    inventory.SetAttributeFilter("station_id = '" + str(station).replace("'", "''") + "'")
    source = inventory.GetNextFeature()
    assert source.GetGeometryRef().Equals(point.GetGeometryRef())
    boundary = gdal.Open(str(case / "boundary.tif")).ReadAsArray()
    assert np.count_nonzero((boundary == 2) | (boundary == 4)) == 1
    assert boundary[outlet_cell(run_manifest)] == (4 if run_manifest["boundary"].get("type") == "fixed_depth" else 2)
    roughness = gdal.Open(str(case / "manning.tif")).ReadAsArray()
    assert np.all(roughness[model_mask] > 0)
    assert run_manifest["synthetic"]["expected_rain_m3"] == model_mask.sum() * grid.step**2 * .010

    event = case / "event"
    with (event / "intervals.csv").open(encoding="ascii", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == run_manifest["event"]["intervals"] == 72
    with netCDF4.Dataset(event / "precipitation_depth.nc") as dataset:
        bounds = dataset["time_bounds"][:].data
        np.testing.assert_array_equal(bounds[:, 1] - bounds[:, 0], 300)
        np.testing.assert_array_equal(bounds[:-1, 1], bounds[1:, 0])
        assert dataset["precipitation_depth"].units == "mm"
        assert dataset["radar_flags"].shape == dataset["precipitation_depth"].shape
    for interval in rows:
        raster = gdal.Open(str(event / (interval["map"] + ".tif")))
        assert tuple(raster.GetGeoTransform()) == grid.transform
        rate = raster.ReadAsArray()[model_mask]
        assert np.all(np.isfinite(rate) & (rate >= 0))
        volume = rate.sum(dtype=np.float64) / 12 * grid.step**2 / 1000
        np.testing.assert_allclose(volume, float(interval["model_m3"]), rtol=2e-7, atol=.001)

    result = case / "synthetic_result"
    if require_run or result.exists():
        checked = balance(result / "water_balance.csv", run_manifest["synthetic"]["expected_rain_m3"])
        recorded = json.loads((result / "summary.json").read_text(encoding="utf-8"))
        assert checked["passed"] and all(recorded[name] == value for name, value in checked.items())
        maximum = gdal.Open(str(result / "maximum_water_depth_m.tif"))
        assert maximum.GetGeoTransform() == grid.transform
        assert np.max(maximum.ReadAsArray()[model_mask]) > 0
    print("Pilot artifact checks passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--station", default="101")
    parser.add_argument("--require-run", action="store_true")
    args = parser.parse_args()
    checks = unittest.defaultTestLoader.loadTestsFromTestCase(BinaryYwTest)
    if not unittest.TextTestRunner(verbosity=2).run(checks).wasSuccessful():
        raise SystemExit(1)
    check_files(args.data, args.require_run, args.station)


if __name__ == "__main__":
    main()
