"""Checks for event_fields (NumPy only).

    python3 -m unittest analysis.data_acquisition.precipitation.test_event_fields
"""

import unittest

import numpy as np

from analysis.data_acquisition.precipitation import event_fields as ef


class EventFieldsTest(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(1)
        self.sx, self.sy = rng.uniform(0, 40000, 12), rng.uniform(0, 40000, 12)
        self.sz = rng.uniform(200, 400, 12)
        self.tx, self.ty = np.array([20000.0, self.sx[3]]), np.array([20000.0, self.sy[3]])
        self.tz = np.array([300.0, self.sz[3]])

    def test_utm_known_points(self):
        x, y = ef.lonlat_to_utm32(9.0, 0.0)
        self.assertAlmostEqual(float(x), 500000.0, places=3)
        self.assertAlmostEqual(float(y), 0.0, places=3)
        lon, lat = ef.utm32_to_lonlat(*ef.lonlat_to_utm32(8.8, 50.9))
        self.assertAlmostEqual(float(lon), 8.8, places=7)
        self.assertAlmostEqual(float(lat), 50.9, places=7)  # ~1 cm (third-order series)

    def test_exact_at_station_and_constant_field(self):
        v = np.linspace(0.1, 1.2, 12)
        for method, params in (("nearest", {}), ("idw", {"power": 2, "neighbours": 4, "radius_km": 50}),
                               ("ordinary_kriging", {"model": "exponential", "neighbours": 8, "radius_km": 80})):
            out = ef.interpolate(method, params, self.sx, self.sy, self.sz, v, self.tx, self.ty, self.tz)
            self.assertAlmostEqual(out[1], v[3], places=6, msg=method)   # exact interpolator at a station
        const = np.full(12, 0.4)
        self.assertTrue(np.allclose(ef.interpolate("ked", {"model": "spherical", "neighbours": 8, "radius_km": 80},
                                                   self.sx, self.sy, self.sz, const, self.tx, self.ty, self.tz), 0.4))

    def test_kriging_weights_sum_to_one_and_ked_reproduces_drift(self):
        index, w = ef.interpolation_weights("ordinary_kriging", {"neighbours": 8, "radius_km": 80},
                                            self.sx, self.sy, self.sz, self.tx, self.ty, self.tz)
        self.assertTrue(np.allclose(np.nansum(w, axis=1), 1.0))
        linear = 0.002 * self.sz          # a field that is exactly linear in elevation
        out = ef.interpolate("ked", {"neighbours": 12, "radius_km": 80}, self.sx, self.sy, self.sz, linear,
                             self.tx, self.ty, self.tz)
        self.assertTrue(np.allclose(out, 0.002 * self.tz, atol=1e-9))

    def test_missing_station_values_ignored_and_cache_reused(self):
        v = np.linspace(0.1, 1.2, 12)
        v[3] = np.nan
        cache = {}
        a = ef.interpolate("idw", {"neighbours": 4}, self.sx, self.sy, self.sz, v, self.tx, self.ty, self.tz, cache=cache)
        b = ef.interpolate("idw", {"neighbours": 4}, self.sx, self.sy, self.sz, v * 2, self.tx, self.ty, self.tz, cache=cache)
        self.assertEqual(len(cache), 1)
        self.assertTrue(np.allclose(b, 2 * a))

    def test_variogram_fit_recovers_range_order(self):
        rng = np.random.default_rng(3)
        sx, sy = rng.uniform(0, 60000, 40), rng.uniform(0, 60000, 40)
        d = np.hypot(sx[:, None] - sx, sy[:, None] - sy)
        C = np.exp(-3 * d / 20000)
        L = np.linalg.cholesky(C + 1e-9 * np.eye(40))
        fields = [L @ rng.standard_normal(40) for _ in range(60)]
        fit = ef.fit_variogram("exponential", sx, sy, fields)
        self.assertTrue(fit["fitted"])
        self.assertLess(abs(fit["range_m"] - 20000), 10000)

    def test_parameter_checks(self):
        self.assertEqual(ef.check_params("stations", "idw", {})["neighbours"], 4)
        with self.assertRaises(ValueError):
            ef.check_params("stations", "idw", {"power": 9})
        with self.assertRaises(ValueError):
            ef.check_params("radar", "kriging", {})

    def test_quality_filter_drops_qn1_and_missing(self):
        import csv, gzip, tempfile
        from datetime import datetime, timezone
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            with open(d / "stations.csv", "w", newline="") as f:
                w = csv.writer(f)
                w.writerow(["station_id", "station", "longitude", "latitude", "elevation_m"])
                for i, sid in enumerate(("1", "2", "3")):
                    w.writerow([sid, f"s{sid}", 8.8 + i / 10, 50.9, 300])
            with gzip.open(d / "precipitation.csv.gz", "wt", newline="") as f:
                w = csv.writer(f)
                w.writerow(["station_id", "interval_start", "interval_end", "precipitation_mm", "quality_flag"])
                w.writerow(["1", "2026-01-01T00:00:00Z", "2026-01-01T00:05:00Z", "0.3", "3"])
                w.writerow(["2", "2026-01-01T00:00:00Z", "2026-01-01T00:05:00Z", "9.9", "1"])
                w.writerow(["3", "2026-01-01T00:00:00Z", "2026-01-01T00:05:00Z", "0.1", ""])
            stats = {}
            start = datetime(2026, 1, 1, tzinfo=timezone.utc)
            ids, *_, ends = ef.read_stations(d, start, start + ef.INTERVAL, stats=stats)
            self.assertEqual(ids, ["1"])
            self.assertEqual(stats["rejected_quality"], 2)
            self.assertEqual(list(ends.values())[0], {"1": 0.3})

    def test_loocv_kriging_independent_of_left_out_station(self):
        rng = np.random.default_rng(5)
        fields = [(i, rng.gamma(0.8, 0.3, 12)) for i in range(30)]
        vg = ef.fit_variogram("exponential", self.sx, self.sy, [z for _, z in fields])
        params = {"model": "exponential", "neighbours": 8, "radius_km": 80}
        a = ef.loocv("ordinary_kriging", params, self.sx, self.sy, self.sz, fields, vg)
        changed = [(t, np.where(np.arange(12) == 3, z * 50, z)) for t, z in fields]
        vg2 = ef.fit_variogram("exponential", self.sx, self.sy, [z for _, z in changed])
        b = ef.loocv("ordinary_kriging", params, self.sx, self.sy, self.sz, changed, vg2)
        pa = [p for t, i, o, p in a if i == 3]
        pb = [p for t, i, o, p in b if i == 3]
        self.assertTrue(np.allclose(pa, pb))   # station 3's own values do not reach its prediction

    def test_clipping_is_reported(self):
        v = np.zeros(12)
        v[[0, 1]] = 5.0
        tx = np.linspace(0, 40000, 400)
        ty = np.full(400, 20000.0)
        st = {}
        out = ef.interpolate("ordinary_kriging", {"model": "spherical", "neighbours": 12, "radius_km": 80},
                             self.sx, self.sy, self.sz, v, tx, ty, np.full(400, 300.0),
                             {"model": "spherical", "nugget": 0.0, "range_m": 15000.0}, stats=st)
        self.assertTrue(np.all(out >= 0))
        self.assertIn("clipped_sum_mm", st)

    def test_yw_stamp_is_interval_start(self):
        import io, tarfile, tempfile
        from datetime import datetime, timezone
        from pathlib import Path
        from analysis.data_acquisition.precipitation import radolan_yw as yw

        def member(stamp, value):
            header = (f"YW{stamp:%d%H%M}10000{stamp:%m%y}BY1620142VS 2SW   2.29.1PR E-02INT   5GP 900x 900MS 0<>"
                      ).encode("ascii") + b"\x03"
            data = np.full((900, 900), value, dtype="<u2")
            return header + data.tobytes()

        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            with tarfile.open(d / "YW-261008.tar.gz", "w:gz") as tar:
                for minute, value in ((0, 100), (5, 200)):
                    stamp = datetime(2026, 10, 8, 5, minute, tzinfo=timezone.utc)
                    blob = member(stamp, value)
                    info = tarfile.TarInfo(f"raa01-yw_10000-{stamp:%y%m%d%H%M}-dwd---bin")
                    info.size = len(blob)
                    tar.addfile(info, io.BytesIO(blob))
            start = datetime(2026, 10, 8, 5, 0, tzinfo=timezone.utc)
            out = list(yw.event_records(d, start, start + 2 * ef.INTERVAL, (slice(0, 2), slice(0, 2))))
        ends = [o[0] for o in out]
        self.assertEqual(ends, [start + ef.INTERVAL, start + 2 * ef.INTERVAL])
        self.assertAlmostEqual(float(out[0][1][0, 0]), 1.0)   # file stamped 05:00 fills (05:00, 05:05]
        self.assertEqual(out[0][4], "raa01-yw_10000-2610080500-dwd---bin")


if __name__ == "__main__":
    unittest.main()
