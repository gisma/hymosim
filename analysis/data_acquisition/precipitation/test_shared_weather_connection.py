"""MeteoDock connection compatibility and canonical-setting precedence."""

import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from analysis.data_acquisition.precipitation import shared_weather


class WeatherConnectionTest(unittest.TestCase):
    def test_canonical_and_legacy_connections_reach_same_catalog(self):
        catalog = {"schema_version": 1, "products": {"synthetic.weather": {}}}
        for archive_key, cli_key in (("METEODOCK_ARCHIVE", "METEODOCK_CLI"),
                                     ("BURGWALDHYDRO_METEO_ARCHIVE", "BURGWALDHYDRO_METEO_CLI")):
            with self.subTest(archive_key=archive_key), patch.dict("os.environ", {
                archive_key: "/tmp/synthetic-weather", cli_key: "/tmp/fake-meteodock"}, clear=True), \
                    patch.object(shared_weather.subprocess, "run", return_value=
                                 subprocess.CompletedProcess([], 0, json.dumps(catalog), "")) as run:
                self.assertTrue(shared_weather.configured())
                self.assertEqual(shared_weather.catalogue(), catalog)
                self.assertEqual(run.call_args.args[0], ["/tmp/fake-meteodock", "catalog", "--archive",
                                                        str(Path("/tmp/synthetic-weather").resolve())])

    def test_canonical_connection_takes_precedence(self):
        with patch.dict("os.environ", {"METEODOCK_ARCHIVE": "/tmp/current", "METEODOCK_CLI": "meteodock",
                                      "BURGWALDHYDRO_METEO_ARCHIVE": "/tmp/old",
                                      "BURGWALDHYDRO_METEO_CLI": "icond2arch"}, clear=True), \
                patch.object(shared_weather.subprocess, "run", return_value=
                             subprocess.CompletedProcess([], 0, '{"state":"missing"}', "")) as run:
            self.assertEqual(shared_weather.forecast_status(), {"state": "missing"})
            self.assertEqual(run.call_args.args[0], ["meteodock", "forecast-status", "--archive",
                                                    str(Path("/tmp/current").resolve())])

    def test_default_command_and_unconfigured_state(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertFalse(shared_weather.configured())
        with patch.dict("os.environ", {"METEODOCK_ARCHIVE": "/tmp/weather"}, clear=True), \
                patch.object(shared_weather.subprocess, "run", return_value=
                             subprocess.CompletedProcess([], 0, '{}', "")) as run:
            shared_weather.forecast_status()
            self.assertEqual(run.call_args.args[0][0], "meteodock")
