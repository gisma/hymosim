"""Checks for the catchment register, releases and per-case paths (standard library only).

    python3 -m unittest spec.test_cases
"""

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from analysis.run_control.worker import process_one, process_task
from spec import cases
from spec.job_protocol import jobs, submit
from spec.task_protocol import submit_task, tasks

ROWS = [  # station_id, watercourse, area_km2, review, coverage_open, touches_terrain_edge
    ("101", "Rotes Wasser", 27.2, "", 0, 0),
    ("108", "untere Bentreff", 48.5, "junction_in_inventory", 0, 0),
    ("122 neu", "Nemphe", 11.2, "", 0, 0),
    ("200", "Edge brook", 1.0, "", 0, 1),
]


class CasesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name)
        path = self.data / cases.DELINEATION
        path.parent.mkdir(parents=True)
        con = sqlite3.connect(path)
        con.execute("create table candidate_catchments (station_id text, watercourse text, drainage_group text, "
                    "area_km2 real, review text, coverage_open int, touches_terrain_edge int, "
                    "upstream_may_extend int, shift_m real, evidence text)")
        con.executemany("insert into candidate_catchments values (?, ?, 'x', ?, ?, ?, ?, 0, 5, 'named_watercourse')", ROWS)
        con.commit()
        con.close()

    def status(self):
        return {r["station"]: r["status"] for r in cases.register(self.data)}

    def prepare_fixture(self, station):
        where = cases.paths(self.data, cases.case_name(station))
        where.case.mkdir(parents=True)
        where.viewer.mkdir(parents=True)
        (where.case / "case.json").write_text("{}")
        (where.viewer / "grid.json").write_text("{}")
        return cases.case_name(station)

    def test_names_and_paths(self):
        self.assertEqual(cases.case_name("122 neu"), "station_122_neu")
        p = cases.paths(self.data, "station_122_neu")
        self.assertEqual(p.domain, self.data / "derived/domain/122_neu")
        self.assertEqual(p.viewer, self.data / "published/viewer/station_122_neu")
        for bad in ("../x", "station_../x", "station_", "101", None):
            with self.assertRaises(ValueError):
                cases.paths(self.data, bad)

    def test_status_release_and_ready(self):
        self.assertEqual(self.status(), {"101": "available", "108": "review", "122 neu": "available", "200": "blocked"})
        with self.assertRaises(ValueError):
            cases.may_prepare(self.data, "108")
        with self.assertRaises(ValueError):
            cases.release(self.data, "108", "too short")
        with self.assertRaises(ValueError):
            cases.release(self.data, "101", "no review flags to release here")
        with self.assertRaises(ValueError):
            cases.release(self.data, "200", "coverage is open, cannot be released")
        record = cases.release(self.data, "108", "Outlet cell lies downstream of the Liederbach confluence")
        self.assertEqual(record["review"], "junction_in_inventory")
        self.assertEqual(self.status()["108"], "available")
        cases.may_prepare(self.data, "108")
        for folder in (cases.paths(self.data, "station_101").case, cases.paths(self.data, "station_101").viewer):
            folder.mkdir(parents=True)
        (cases.paths(self.data, "station_101").case / "case.json").write_text("{}")
        with self.assertRaises(ValueError):
            cases.runnable(self.data, "station_101")
        (cases.paths(self.data, "station_101").viewer / "grid.json").write_text("{}")
        cases.runnable(self.data, "station_101")
        self.assertEqual(self.status()["101"], "ready")

    def test_prepare_task_validation(self):
        with self.assertRaises(ValueError):
            submit_task(self.data / "tasks", {"task": "prepare_catchment", "params": {"station": "108"}})
        with self.assertRaises(ValueError):
            submit_task(self.data / "tasks", {"task": "prepare_catchment", "params": {"station": "999"}})
        item = submit_task(self.data / "tasks", {"task": "prepare_catchment", "params": {"station": "122 neu"}})
        self.assertEqual(item["commands"][0][-2:], ["--station", "122 neu"])
        with self.assertRaises(ValueError):   # event products need a prepared case
            submit_task(self.data / "tasks", {"task": "build_event", "params": {
                "start": "2026-10-08T04:25", "end": "2026-10-08T05:25", "source": "radar", "method": "nearest",
                "case": "station_108"}})

    def test_hold_applies_to_prepared_and_queued_cases(self):
        case = self.prepare_fixture("122 neu")
        request = {"case": case, "scenario": "synthetic"}
        submit(self.data / "jobs", request)
        submit_task(self.data / "tasks", {"task": "build_event", "params": {
            "start": "2022-11-30T23:55", "end": "2022-12-01T00:00",
            "source": "icon_openmeteo", "method": "triangle", "case": case, "fetch": False,
        }})
        cases.hold(self.data, "122 neu", "Eder tributaries are set aside by project decision")
        self.assertEqual(self.status()["122 neu"], "on_hold")
        with self.assertRaisesRegex(ValueError, "on hold"):
            cases.may_prepare(self.data, "122 neu")
        with self.assertRaisesRegex(ValueError, "on hold"):
            submit(self.data / "jobs", request)
        with patch("analysis.run_control.worker.execute", side_effect=AssertionError("Held model started")):
            self.assertTrue(process_one(self.data, "grass", "itzi"))
        with patch("analysis.run_control.worker.subprocess.run", side_effect=AssertionError("Held task started")):
            self.assertTrue(process_task(self.data))
        for records in (jobs(self.data / "jobs"), tasks(self.data / "tasks")):
            (job,) = records
            self.assertEqual(job["status"], "failed")
            self.assertIn("on hold", job["message"])

    def test_prepared_files_do_not_override_coverage_or_review(self):
        for station, reason in (("108", "unreleased review"), ("200", "terrain coverage")):
            case = self.prepare_fixture(station)
            with self.assertRaisesRegex(ValueError, reason):
                cases.runnable(self.data, case)

    def test_cached_open_meteo_event_does_not_queue_acquisition(self):
        case = self.prepare_fixture("101")
        item = submit_task(self.data / "tasks", {"task": "build_event", "params": {
            "start": "2022-11-30T23:55", "end": "2022-12-01T00:00",
            "source": "icon_openmeteo", "method": "triangle", "case": case, "fetch": False,
        }})
        self.assertEqual(len(item["commands"]), 1)
        self.assertIn("analysis.data_acquisition.precipitation.event_fields", item["commands"][0])


if __name__ == "__main__":
    unittest.main()
