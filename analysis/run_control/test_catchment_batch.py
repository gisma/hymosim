"""Optional batch scope, eligibility and manual-retention semantics."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from analysis.run_control import catchment_batch
from webserver.operations import queue_batch


class BatchTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.data = Path(self.temporary.name)
        self.rows = [{"case": "station_101", "station": "101", "status": "ready"},
                     {"case": "station_108", "station": "108", "status": "available"},
                     {"case": "station_102", "station": "102", "status": "review"}]

    def test_batch_is_explicit_deduplicated_and_never_releases_review(self):
        body = {"task": "catchment_batch", "params": {"cases": ["station_101", "station_108"], "action": "prepare_and_compute"}}
        with patch.object(catchment_batch.cases, "register", return_value=self.rows):
            first = queue_batch(self.data, body)
            second = queue_batch(self.data, body)
            self.assertEqual(first["id"], second["id"])
            self.assertEqual(len(list((self.data / "tasks").glob("*/status.json"))), 1)
            with self.assertRaisesRegex(ValueError, "released"):
                queue_batch(self.data, {"task": "catchment_batch", "params": {"cases": ["station_102"], "action": "prepare"}})
        self.assertFalse((self.data / "operations/forecast.json").exists())
        self.assertFalse((self.data / "jobs").exists())

    def test_prepares_only_missing_and_queues_manual_jobs_without_running_solver(self):
        with patch.object(catchment_batch.cases, "register", return_value=self.rows), \
             patch.object(catchment_batch.cases, "runnable"), \
             patch("analysis.run_control.prepare_case.prepare_case") as prepare_case, \
             patch("analysis.data_acquisition.precipitation.forecast_bundle.synchronize", return_value=self.data / "bundle"), \
             patch("analysis.modelling.forcing.forecast.prepare", return_value="20260101T0000_20260103T0000/icon_forecast-triangle"):
            result = catchment_batch.execute(self.data, ["station_101", "station_108"], "prepare_and_compute")
            prepare_case.assert_called_once_with(self.data, "108")
        self.assertFalse(result["errors"])
        records = [json.loads(path.read_text()) for path in (self.data / "jobs").glob("*/status.json")]
        self.assertEqual(len(records), 2)
        self.assertTrue(all(record["status"] == "queued" and record["manual_batch"] and "operational" not in record for record in records))
