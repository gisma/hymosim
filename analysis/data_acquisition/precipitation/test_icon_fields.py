import csv
import gzip
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from analysis.data_acquisition.precipitation import icon_fields


def write_openmeteo(data, hours):
    folder = data / "raw/open-meteo/icon_d2"
    folder.mkdir(parents=True)
    # two triangles forming the square 8.8..8.9 E, 50.9..51.0 N
    tri = [((8.8, 50.9), (8.9, 50.9), (8.8, 51.0)), ((8.9, 50.9), (8.9, 51.0), (8.8, 51.0))]
    with open(folder / "points.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["cell_index", "latitude", "longitude", "vlat1", "vlon1", "vlat2", "vlon2", "vlat3", "vlon3"])
        for i, t in enumerate(tri):
            w.writerow([100 + i, 0, 0, t[0][1], t[0][0], t[1][1], t[1][0], t[2][1], t[2][0]])
    times = [f"2026-11-01T{h:02d}:00" for h in range(hours)]
    body = [{"latitude": 0, "longitude": 0, "elevation": 0,
             "hourly": {"time": times, "precipitation": [float(h) * (i + 1) for h in range(hours)]}}
            for i in range(2)]
    with gzip.open(folder / "2026-11.json.gz", "wt") as f:
        json.dump(body, f)


class IconFieldsTest(unittest.TestCase):
    def test_assign_cells(self):
        vlon = np.array([[0, 1, 0], [1, 1, 0]], float)
        vlat = np.array([[0, 0, 1], [0, 1, 1]], float)
        which = icon_fields.assign_cells(np.array([0.2, 0.8]), np.array([0.2, 0.8]), vlon, vlat)
        self.assertEqual(list(which), [0, 1])
        with self.assertRaises(ValueError):
            icon_fields.assign_cells(np.array([2.0]), np.array([2.0]), vlon, vlat)

    def test_openmeteo_uniform_hours(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            write_openmeteo(data, 6)
            start = datetime(2026, 11, 1, 2, 0, tzinfo=timezone.utc)
            end = datetime(2026, 11, 1, 3, 0, tzinfo=timezone.utc)
            series, prov = icon_fields.openmeteo_series(data, np.array([8.82, 8.88]), np.array([50.92, 50.98]),
                                                        start, end)
            self.assertEqual(len(series), 12)
            # hour ending 03:00 holds 3 mm (triangle 0) and 6 mm (triangle 1), spread over 12 intervals
            total = sum(d for _, d, _ in series)
            self.assertTrue(np.allclose(total, [3.0, 6.0]))
            self.assertEqual(prov["native_interval_min"], 60)

    def test_openmeteo_negative_rain_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            write_openmeteo(data, 2)
            path = data/"raw/open-meteo/icon_d2/2026-11.json.gz"
            with gzip.open(path,"rt") as stream:body=json.load(stream)
            body[0]["hourly"]["precipitation"][1] = -1
            with gzip.open(path,"wt") as stream:json.dump(body,stream)
            with self.assertRaises(ValueError):
                icon_fields.openmeteo_series(data,np.array([8.82]),np.array([50.92]),
                    datetime(2026,11,1,tzinfo=timezone.utc),datetime(2026,11,1,1,tzinfo=timezone.utc))

    def test_openmeteo_missing_hour(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            write_openmeteo(data, 2)
            with self.assertRaises(ValueError):
                icon_fields.openmeteo_series(data, np.array([8.82]), np.array([50.92]),
                                             datetime(2026, 11, 1, 4, tzinfo=timezone.utc),
                                             datetime(2026, 11, 1, 5, tzinfo=timezone.utc))

    def test_openmeteo_hour_ending_at_month_boundary(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            write_openmeteo(data, 2)
            folder = data / "raw/open-meteo/icon_d2"
            with gzip.open(folder / "2026-11.json.gz", "rt") as handle:
                body = json.load(handle)
            for point in body:
                point["hourly"]["precipitation"][0] = 12.0
            with gzip.open(folder / "2026-11.json.gz", "wt") as handle:
                json.dump(body, handle)
            start = datetime(2026, 10, 31, 23, 55, tzinfo=timezone.utc)
            end = datetime(2026, 11, 1, tzinfo=timezone.utc)
            series, provenance = icon_fields.openmeteo_series(data, np.array([8.82]), np.array([50.92]), start, end)
            self.assertEqual(len(series), 1)
            self.assertEqual(series[0][0], end)
            np.testing.assert_array_equal(series[0][1], [1.0])
            self.assertEqual(provenance["files"], ["2026-11.json.gz"])


if __name__ == "__main__":
    unittest.main()
