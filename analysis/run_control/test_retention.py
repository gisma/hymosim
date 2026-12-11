"""Synthetic retention boundaries; no production files are used."""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from analysis.run_control.retention import rotate


class RetentionTests(unittest.TestCase):
    def test_only_expired_finished_automatic_runs_rotate_then_purge(self):
        now = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)
        with TemporaryDirectory() as temporary:
            data = Path(temporary)
            def job(char, *, automatic=True, status="completed", age=8, protected=False):
                identifier = char*32
                root = data / "jobs" / identifier
                root.mkdir(parents=True)
                (root / "result.txt").write_text("synthetic result")
                (root / "status.json").write_text(json.dumps({"id": identifier, "status": status,
                    "updated_at": (now-timedelta(days=age)).isoformat(), "operational": {"horizon_hours": 48} if automatic else None,
                    "retention_protected": protected}))
                return root
            expired = job("a")
            manual = job("b", automatic=False)
            running = job("c", status="running")
            fresh = job("d", age=6)
            protected = job("e", protected=True)
            queued = job("f", status="queued")
            retained = job("1")
            (retained / "manual-retention.request").write_text("synthetic explicit manual reuse")
            self.assertEqual(rotate(data, now=now, dry_run=True)["moved"], ["a"*32])
            self.assertTrue(expired.exists())
            report = rotate(data, now=now)
            self.assertEqual(report["moved"], ["a"*32])
            trash = data / "trash/forecast-retention" / ("a"*32)
            self.assertTrue((trash / "result.txt").is_file())
            self.assertTrue(all(path.exists() for path in (manual, running, fresh, protected, queued)))
            self.assertFalse(rotate(data, now=now+timedelta(hours=23))["purged"])
            self.assertEqual(rotate(data, now=now+timedelta(hours=24))["purged"], ["a"*32])
            self.assertFalse(trash.exists())
            self.assertTrue(manual.exists())
