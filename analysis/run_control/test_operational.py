"""Synthetic scheduling checks: no credentials, provider downloads or model runs."""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from analysis.run_control import operational
from spec.job_protocol import store


class OperationalTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.data = Path(self.temporary.name)
        (self.data / "operations").mkdir()
        self.config = {"schema_version":1,"enabled":True,"horizon_hours":48,"poll_minutes":5,
                       "cases":["station_101","station_108"],"scheduler":"cron"}
        store(self.data / "operations/forecast.json",self.config)

    def test_only_cron_schedules_and_active_task_prevents_duplicates(self):
        now = datetime(2026,1,1,tzinfo=timezone.utc)
        self.assertFalse(operational.schedule(self.data,now=now))
        self.assertTrue(operational.schedule(self.data,now=now,trigger="cron"))
        self.assertFalse(operational.schedule(self.data,now=now+timedelta(minutes=10),trigger="cron"))
        self.assertEqual(len(list((self.data / "tasks").glob("*/status.json"))),1)

    def test_active_model_pair_blocks_a_new_input_task(self):
        identifier="b"*32
        folder=self.data/"jobs"/identifier;folder.mkdir(parents=True)
        store(folder/"status.json",{"id":identifier,"status":"running","updated_at":"2026-01-01T00:00:00Z","operational":{"horizon_hours":48}})
        self.assertFalse(operational.schedule(self.data,trigger="cron"))
        self.assertEqual(json.loads(operational.status_path(self.data).read_text())["state"],"modelling")

    def test_cron_registration_preserves_unrelated_entries_and_is_idempotent(self):
        table="0 1 * * * /example/unrelated\n"
        def execute(command,**kwargs):
            nonlocal table
            if command==["crontab","-l"]:
                return type("Result",(),{"returncode":0,"stdout":table,"stderr":""})()
            self.assertEqual(command,["crontab","-"])
            table=kwargs["input"]
        with patch.object(operational.subprocess,"run",side_effect=execute):
            operational.install_cron(self.data)
            operational.install_cron(self.data)
        self.assertIn("/example/unrelated",table)
        self.assertEqual(table.count("# burgwaldhydro-forecast-"),1)
        self.assertIn("0 * * * *",table)
        self.assertIn(" tick ",table)

    def test_policy_gates_daily_and_three_hour_checks_in_berlin(self):
        self.config["run_policy"] = operational.DEFAULT_POLICY
        store(self.data / "operations/forecast.json", self.config)
        store(operational.status_path(self.data), {"daily_date": "2026-01-01"})
        # 04:00 Berlin is neither daily-due nor a 3-hour check boundary.
        self.assertFalse(operational.schedule(self.data, now=datetime(2026, 1, 1, 3, tzinfo=timezone.utc), trigger="cron"))
        self.assertTrue(operational.schedule(self.data, now=datetime(2026, 1, 1, 5, tzinfo=timezone.utc), trigger="cron"))
        self.assertFalse(operational.daily_due(operational.DEFAULT_POLICY, {}, datetime(2026, 1, 1, 1, tzinfo=timezone.utc)))
        self.assertTrue(operational.daily_due(operational.DEFAULT_POLICY, {}, datetime(2026, 1, 1, 2, tzinfo=timezone.utc)))
        # Spring transition: 01:00 UTC is 03:00 local, which still occurs once.
        self.assertTrue(operational.daily_due(operational.DEFAULT_POLICY, {}, datetime(2026, 3, 29, 1, tzinfo=timezone.utc)))

    def test_off_disables_scheduling_without_changing_existing_work(self):
        self.config["enabled"] = False
        store(self.data / "operations/forecast.json", self.config)
        self.assertFalse(operational.schedule(self.data, trigger="cron", force=True))
        self.assertFalse((self.data / "tasks").exists())

    def test_rain_checks_queue_only_affected_cases_and_reuse_the_same_input(self):
        self.config["run_policy"] = operational.DEFAULT_POLICY
        store(self.data / "operations/forecast.json", self.config)
        store(operational.status_path(self.data), {"daily_date": "2026-01-01"})
        bundle = self.data / "bundle"
        bundle.mkdir()
        store(bundle / "manifest.json", {"forecast_reference_time_utc": "2026-01-01T00:00:00+00:00"})
        def assess(data, case, *args, **kwargs):
            return {"triggered": case == "station_108", "max_1h_mm": 16 if case == "station_108" else 1}
        with patch("analysis.data_acquisition.precipitation.forecast_bundle.synchronize", return_value=bundle), \
             patch("analysis.modelling.forcing.forecast.prepare", return_value="20260101T0000_20260103T0000/icon_forecast-triangle"), \
             patch("analysis.run_control.forecast_trigger.assess", side_effect=assess), \
             patch.object(operational.cases, "runnable"):
            now = datetime(2026, 1, 1, 5, tzinfo=timezone.utc)
            first = operational.cycle(self.data, now=now)
            second = operational.cycle(self.data, now=now)
        self.assertEqual(list(first), ["station_108"])
        self.assertEqual(first, second)
        self.assertEqual(len(list((self.data / "jobs").glob("*/status.json"))), 1)
        job = next(operational.jobs(self.data / "jobs"))
        self.assertEqual(job["operational"]["trigger"], "heavy_rain")
        self.assertEqual(job["operational"]["policy_approval"], "provisional_project_group_review")


if __name__ == "__main__":
    unittest.main()
