"""HTTP station-administration tests using temporary synthetic records only."""

from http.server import ThreadingHTTPServer
import json
import re
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from webserver.server import WorkspaceHandler
from webserver.station_preview import seed
from webserver.test_support import signed_in


class StationWebTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), WorkspaceHandler)
        self.server.data = self.data
        self.addCleanup(self.server.server_close)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.shutdown)
        self.base = "http://127.0.0.1:" + str(self.server.server_port)
        self.client, _ = signed_in(self.data, self.base)
        opening = patch("webserver.test_stations.urlopen", self.client.open)
        opening.start()
        self.addCleanup(opening.stop)

    def get(self):
        with urlopen(self.base + "/api/stations") as response:
            return json.load(response)

    def post(self, action, body, *, origin=None):
        request = Request(self.base + "/api/stations/" + action, json.dumps(body).encode(),
                          headers={"Content-Type": "application/json", "Origin": origin or self.base})
        try:
            response = urlopen(request)
        except HTTPError as error:
            response = error
        with response:
            return response.status, json.load(response)

    def test_page_and_assets_work_before_initialisation_without_case_inputs(self):
        for route, kind in (("/stations", "text/html"), ("/stations.js", "text/javascript"), ("/stations.css", "text/css")):
            with urlopen(self.base + route) as response:
                self.assertEqual(response.headers.get_content_type(), kind)
        with urlopen(self.base + "/") as response:
            self.assertIn(b'href="/stations"', response.read())
        self.assertFalse(self.get()["initialised"])
        self.assertFalse((self.data / "private/stations.sqlite3").exists())
        status, _ = self.post("init", {})
        self.assertEqual(status, 201)
        self.assertTrue(self.get()["initialised"])
        self.assertFalse(self.get()["demo"])

    def test_form_workflow_persists_inventory_and_deployment_history(self):
        self.post("init", {})
        for action, body in (
            ("add-station", {"station_id": "synthetic-station", "name": "Synthetic station"}),
            ("add-site", {"site_id": "synthetic-site", "station_id": "synthetic-station", "name": "Synthetic site"}),
            ("add-device", {"device_id": "synthetic-device", "name": "Synthetic logger", "kind": "logger"}),
            ("deploy", {"deployment_id": "synthetic-deployment", "device_id": "synthetic-device", "site_id": "synthetic-site",
                        "started_at": "2026-12-01", "recorded_by": "synthetic-operator"}),
            ("update-device", {"device_id": "synthetic-device", "condition": "needs_check"}),
            ("close-deployment", {"deployment_id": "synthetic-deployment", "ended_at": "2026-12-02", "recorded_by": "synthetic-operator"}),
        ):
            with self.subTest(action=action):
                status, result = self.post(action, body)
                self.assertEqual(status, 201, result)
        snapshot = self.get()
        self.assertEqual(snapshot["devices"][0]["condition"], "needs_check")
        self.assertEqual(snapshot["deployments"][0]["ended_at"], "2026-12-02")
        self.assertEqual(snapshot["deployments"][0]["site_id"], "synthetic-site")

    def test_station_language_assets_and_catalog_contract(self):
        with urlopen(self.base + "/stations") as response:
            page = response.read().decode()
        self.assertIn('src="/station-i18n.js"', page)
        self.assertIn('id="station-language"', page)
        catalogs = {}
        for language in ("en", "de"):
            with urlopen(self.base + f"/i18n/stations.{language}.json") as response:
                self.assertEqual(response.headers.get_content_type(), "application/json")
                catalogs[language] = json.load(response)
            self.assertEqual(catalogs[language]["language"], language)
        english, german = (catalogs[language]["messages"] for language in ("en", "de"))
        self.assertEqual(english.keys(), german.keys())
        for key in english:
            self.assertEqual(set(re.findall(r"\{\w+\}", english[key])), set(re.findall(r"\{\w+\}", german[key])), key)
        self.assertEqual(german["Device"], "Gerät")
        for key in re.findall(r'data-i18n(?:-aria-label|-placeholder)?="([^"]+)"', page):
            from html import unescape
            self.assertIn(unescape(key), english)
        self.assertFalse(self.get()["initialised"], "Language assets never initialise or change the registry.")

    def test_invalid_or_foreign_requests_do_not_change_the_registry(self):
        status, _ = self.post("init", {}, origin="https://unrelated.example")
        self.assertEqual(status, 403)
        self.assertFalse((self.data / "private/stations.sqlite3").exists())
        self.post("init", {})
        status, _ = self.post("add-device", [])
        self.assertEqual(status, 400)
        status, _ = self.post("add-device", {"device_id": "synthetic-device", "name": "Synthetic device", "kind": "sensor", "hub_id": "invented"})
        self.assertEqual(status, 400)
        self.assertEqual(self.get()["devices"], [])
        body = {"device_id": "synthetic-device", "name": "Synthetic device", "kind": "sensor"}
        self.assertEqual(self.post("add-device", body)[0], 201)
        self.assertEqual(self.post("add-device", body)[0], 409)
        self.assertEqual(len(self.get()["devices"]), 1)

    def test_workspace_reads_edits_and_assignments_from_the_same_store(self):
        self.post("init", {})
        for action, body in (
            ("add-site", {"site_id": "synthetic-site", "name": "Original site", "watercourse": "Synthetic stream"}),
            ("add-device", {"device_id": "synthetic-device", "name": "Synthetic sensor", "kind": "sensor"}),
            ("add-stream", {"stream_id": "synthetic-stream", "device_id": "synthetic-device", "collector": "mikrotik",
                            "source_device_id": "synthetic-source", "sensor_family": "PS-LB", "source": "Synthetic identity evidence"}),
            ("save-assignment", {"assignment_id": "synthetic-assignment", "site_id": "synthetic-site", "stream_id": "synthetic-stream",
                                 "sensor_family": "PS-LB", "sensor_offset_m": 0}),
            ("update-site", {"site_id": "synthetic-site", "name": "Updated registry site"}),
        ):
            self.assertEqual(self.post(action, body)[0], 201)
        with urlopen(self.base + "/api/network") as response:
            network = json.load(response)
        self.assertEqual(network["source"], "station registry")
        self.assertEqual(network["sites"][0]["name"], "Updated registry site")
        self.assertEqual(network["assignment"][0]["sensor_offset_m"], 0)
        with urlopen(self.base + "/api/pipeline") as response:
            products = json.load(response)["products"]
        assignment = next(r for r in products if r["product"] == "Registry sensor assignments")
        self.assertEqual(assignment["status"], "incomplete")

    def test_preview_is_explicitly_labelled_and_keeps_gateways_independent(self):
        seed(self.data)
        self.server.station_demo = True
        snapshot = self.get()
        self.assertTrue(snapshot["demo"])
        self.assertEqual(len(snapshot["devices"]), 5)
        self.assertEqual(len(snapshot["deployments"]), 5)
        self.assertEqual(sum(row["kind"] == "gateway" for row in snapshot["devices"]), 1)
        self.assertTrue(all("hub_id" not in row and "gateway_id" not in row for row in snapshot["deployments"]))


if __name__ == "__main__":
    unittest.main()
