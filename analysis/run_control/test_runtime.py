"""Per-start thread selection and live-process isolation."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from analysis.run_control.runtime import solver_threads


class RuntimeTests(unittest.TestCase):
    def test_config_overrides_service_only_for_newly_resolved_runs(self):
        with TemporaryDirectory() as temporary, patch("analysis.run_control.runtime.available_threads", return_value=16):
            data = Path(temporary)
            self.assertEqual(solver_threads(data, {"OMP_NUM_THREADS": "4"}), 4)
            root = data / "operations"
            root.mkdir()
            path = root / "forecast.json"
            path.write_text(json.dumps({"itzi_threads": 8}))
            live_environment = {"OMP_NUM_THREADS": "4"}
            self.assertEqual(solver_threads(data, live_environment), 8)
            self.assertEqual(live_environment["OMP_NUM_THREADS"], "4")
            for value in (0, 17, True, 2.5, "8"):
                path.write_text(json.dumps({"itzi_threads": value}))
                with self.assertRaises(ValueError):
                    solver_threads(data, live_environment)
