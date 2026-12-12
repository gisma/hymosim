"""Checks for the workspace endpoints: geometry decoding, recipe check, data tasks, outlet series.

    python3 -m unittest webserver.test_monitoring
"""

import json
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from analysis.run_control.worker import process_one, process_task
from spec.job_protocol import jobs, store, submit
from spec.pilot_recipe import resolve
from spec.task_protocol import submit_task, tasks
from webserver import monitoring


def gpkg_polygon(ring):
    wkb = struct.pack("<BII", 1, 3, 1) + struct.pack("<I", len(ring)) + b"".join(struct.pack("<dd", *p) for p in ring)
    return b"GP" + bytes([0, 0b00000001]) + struct.pack("<i", 25832) + wkb  # no envelope, little endian


class MonitoringTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name)

    def test_gpkg_polygon(self):
        ring = [(0, 0), (10, 0), (10, 10), (0, 0)]
        geom = monitoring.gpkg_geometry(gpkg_polygon(ring))
        self.assertEqual(geom["type"], "Polygon")
        self.assertEqual(geom["coordinates"][0][2], [10.0, 10.0])

    def test_recipe_check_volume(self):
        case = self.data / "derived/itzi/station_101"
        case.mkdir(parents=True)
        (case / "case.json").write_text(json.dumps({"active_cells": 100, "grid": {"step": 10}}))
        viewer = self.data / "published/viewer/station_101"
        viewer.mkdir(parents=True)
        (viewer / "grid.json").write_text("{}")
        r = resolve({"model": "itzi"}, self.data, case="station_101")
        self.assertAlmostEqual(r["rain_volume_m3"], 20 * 0.5 / 1000 * 10000)
        with self.assertRaises(ValueError):
            resolve({"model": "lisflood_fp"}, self.data)

    def test_pipeline_icon_sources(self):
        sync = self.data / "raw/icon-d2-archive/sync"
        sync.mkdir(parents=True)
        (sync / "sync_log.csv").write_text(
            "source,window_start,window_end,started_utc,finished_utc,rsync_status,files_changed,rsync_version\n"
            "/a,2026-11-30,2026-12-02,t0,2026-12-01T12:29:25Z,0,61,3.2.7\n")
        (self.data / "raw/icon-d2-archive/data/2026/12/2026-12-01").mkdir(parents=True)
        om = self.data / "raw/open-meteo/icon_d2"
        om.mkdir(parents=True)
        (om / "requests.csv").write_text(
            "month,from,to,final,points,http_status,bytes,checksum,retrieved_utc,hours_received,detail,url\n"
            "2026-11,2026-11-01,2026-11-02,FALSE,137,200,1,x,2026-12-01T17:17:07Z,48,,u\n")
        payload = om / "2026-11.json.gz"
        payload.write_bytes(b"fixture")
        (om / "2026-10.json.gz").write_bytes(b"unverified fixture")
        (om / "coverage").mkdir()
        (om / "coverage/2026-11.json").write_text(json.dumps({
            "schema_version": 1, "month": "2026-11", "from": "2026-11-01", "to": "2026-11-02",
            "hours": 48, "complete": False, "points": 137, "bytes": payload.stat().st_size,
            "modified": int(payload.stat().st_mtime),
        }))
        items = {i["product"]: i for i in monitoring.pipeline(self.data)}
        self.assertIn("1 days mirrored", items["ICON-D2 own archive (mirror)"]["detail"])
        detail = items["ICON-D2 Open-Meteo archive"]["detail"]
        self.assertIn("48 validated hours", detail)
        self.assertIn("partial: 2026-11 through 2026-11-02", detail)
        self.assertIn("1 unverified month files", detail)
        self.assertIn("HTTP 200", detail)
        with self.assertRaisesRegex(ValueError, "MeteoDock"):
            submit_task(self.data / "tasks", {"task": "sync_icon_archive"})
        with patch("spec.task_protocol.shared_weather.configured", return_value=True):
            item = submit_task(self.data / "tasks", {"task": "sync_icon_archive"})
        self.assertEqual(item["commands"][0][3], "analysis.data_acquisition.precipitation.shared_weather")

    def test_task_roundtrip(self):
        item = submit_task(self.data / "tasks", {"task": "init_assignment"})
        self.assertEqual(item["status"], "queued")
        with self.assertRaises(ValueError):
            submit_task(self.data / "tasks", {"task": "rm -rf"})
        self.assertTrue(process_task(self.data))  # fails: no inventory in the temp directory
        (done,) = tasks(self.data / "tasks")
        self.assertEqual(done["status"], "failed")
        self.assertIn("log_tail", done)

    def test_interrupted_data_task_is_recoverable(self):
        task = submit_task(self.data / "tasks", {"task": "init_assignment"})
        task["status"] = "running"
        store(self.data / "tasks" / task["id"] / "status.json", task)
        with patch("analysis.run_control.worker.subprocess.run", side_effect=AssertionError("Task replayed")):
            self.assertTrue(process_task(self.data))
        (done,) = tasks(self.data / "tasks")
        self.assertEqual(done["status"], "failed")
        self.assertIn("Submit it again", done["message"])
        self.assertFalse(process_task(self.data))

    def test_netcdf_export_failure_is_reported(self):
        case = self.data / "derived/itzi/station_101"
        case.mkdir(parents=True)
        (case / "case.json").write_text("{}")
        viewer = self.data / "published/viewer/station_101"
        viewer.mkdir(parents=True)
        (viewer / "grid.json").write_text("{}")
        job = submit(self.data / "jobs", {"case": "station_101", "scenario": "synthetic"})

        def solver(command, *_):
            output = Path(command[command.index("--output") + 1])
            (output / "water_depth").mkdir(parents=True)
            (output / "water_depth/layer.json").write_text("{}")
            (output / "summary.json").write_text('{"passed":true,"outflow_m3":1}')
            return 0

        def export(command, *, cwd, check=False):
            self.assertIn("analysis.run_control.export_netcdf", command)
            if check:
                raise subprocess.CalledProcessError(1, command)
            return subprocess.CompletedProcess(command, 1)

        with (patch("analysis.run_control.worker.execute", side_effect=solver),
              patch("analysis.run_control.worker.subprocess.run", side_effect=export)):
            self.assertTrue(process_one(self.data, "grass", "itzi"))
        (failed,) = jobs(self.data / "jobs")
        self.assertEqual(failed["id"], job["id"])
        self.assertEqual(failed["status"], "failed")
        self.assertIn("NetCDF export failed", failed["message"])
        self.assertTrue(failed["result"]["passed"])

    def test_outlet_series_itzi(self):
        result = self.data / "jobs" / ("a" * 32) / "result"
        result.mkdir(parents=True)
        (result / "summary.json").write_text(json.dumps({"passed": True, "settings": {"source": "synthetic"}}))
        (result / "water_balance.csv").write_text(
            "simulation_time,boundary_volume\n2000-01-01 00:00:00,0\n2000-01-01 00:05:00,-30\n")
        s = monitoring.outlet_series(self.data, "a" * 32)
        self.assertEqual((s["model"], s["seconds"], s["discharge_m3s"]), ("itzi", [300.0], [0.1]))


if __name__ == "__main__":
    unittest.main()
