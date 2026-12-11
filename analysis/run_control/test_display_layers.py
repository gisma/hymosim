"""Conservation, selected-window and temporal semantics of prepared display maps."""

from datetime import datetime, timedelta, timezone
import csv
import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from analysis.modelling.forcing import green_ampt
from analysis.run_control import display_layers as display


class DisplayTests(unittest.TestCase):
    def test_partial_clock_intervals_and_midnight_are_not_lost(self):
        start = datetime(2026, 1, 1, 23, 45, tzinfo=timezone.utc)
        times = [(start + timedelta(minutes=5*i)).isoformat() for i in range(1, 8)]
        self.assertEqual(display.hourly_groups(times), [[0, 1, 2], [3, 4, 5, 6]])
        self.assertEqual(display.hourly_groups(times, 15), [[0, 1, 2], [3, 4, 5], [6]])
        self.assertEqual(display.hourly_groups(times, 1440), [[0, 1, 2], [3, 4, 5, 6]])
        with self.assertRaisesRegex(ValueError, "contiguous"):
            display.hourly_groups(times[::2])

    def test_selected_window_maps_conserve_both_rain_and_infiltration(self):
        with TemporaryDirectory() as temporary:
            data = Path(temporary)
            identifier = "a" * 32
            product_id = "20260101T0000_20260101T0200/radar-nearest"
            product = data / "derived/events/station_101" / product_id
            result = data / "jobs" / identifier / "result"
            result.mkdir(parents=True)
            (product / "frames").mkdir(parents=True)
            grid = SimpleNamespace(width=3, height=1, west=0, north=10, step=10, x=np.array([5, 15]),
                                   cell_area=100, mask=np.array([[True, True, False]]))
            def full(values):
                array = np.full((1, 3), -9999., dtype=np.float32)
                array[grid.mask] = values
                return array
            grid.full = full
            def frame(path):
                with gzip.open(path, "rb") as stream:
                    return np.frombuffer(stream.read(), "<f4").reshape(1, 3)
            grid._frame = frame
            times = [(datetime(2026, 1, 1, tzinfo=timezone.utc)+timedelta(minutes=5*i)).isoformat()
                     for i in range(1, 25)]
            rows = [{"end_utc": t} for t in times]
            with (product / "intervals.csv").open("w") as stream:
                writer = csv.DictWriter(stream, fieldnames=["end_utc"])
                writer.writeheader(); writer.writerows(rows)
            (product / "product.json").write_text(json.dumps({"source": "radar"}))
            (product / "frames/layer.json").write_text(json.dumps({"times": times, "unit": "mm / 5 min"}))
            for i in range(24):
                display.save_frame(product / "frames", i, grid, [1, 2])
            selected = times[2:17]
            (result / "run_rain").mkdir()
            (result / "run_rain/layer.json").write_text(json.dumps({"times": selected, "unit": "mm / 5 min"}))
            cumulative = np.zeros(2)
            params = [np.array([0., 1.]), np.array([0., 0.]), np.array([0., 0.])]
            for i in range(len(selected)):
                net, cumulative = green_ampt.effective_rain([1, 2], cumulative, *params)
                display.save_frame(result / "run_rain", i, grid, net)
            green_ampt.write_layers(result / "infiltration", grid, params, {})
            settings = {"source": "event", "event_product": product_id, "event_start": 2,
                        "event_steps": len(selected), "infiltration_method": "green_ampt"}
            (result.parent / "status.json").write_text(json.dumps({"case": "station_101", "settings": settings}))
            (result / "summary.json").write_text(json.dumps({"rainfall_partition": {"infiltrated_m3": 15/12*.1}}))
            with patch.object(display, "CaseGrid", return_value=grid):
                report = display.publish(data, identifier)
                self.assertIn("infiltration_total", report["layers"])
                display.publish(data, identifier)  # idempotent
            loss = frame(result / "infiltration_total/000.f32.gz")
            np.testing.assert_allclose(loss, [[0, 15/12, -9999]], atol=1e-6)
            for suffix in ("15min", "30min", "hourly", "24h"):
                root = result / ("rain_gross_" + suffix)
                metadata = display.read(root / "layer.json")
                total = sum(frame(root / f"{i:03d}.f32.gz")[grid.mask] for i in range(len(metadata["times"])))
                np.testing.assert_allclose(total, [15, 30])
                self.assertEqual(metadata["bounds"][0][0], times[1])
                self.assertEqual(metadata["bounds"][-1][1], times[16])
            audit = display.read(result / "rainfall_partition_audit.json")
            self.assertTrue(audit["replay_checked"])
            self.assertLess(audit["max_replay_difference_mm"], 1e-6)
            # Incorrect saved units are rejected, not silently rescaled.
            (result / "run_rain/layer.json").write_text(json.dumps({"times": selected, "unit": "mm/h"}))
            with patch.object(display, "CaseGrid", return_value=grid), self.assertRaisesRegex(ValueError, "unit"):
                display.publish(data, identifier)
