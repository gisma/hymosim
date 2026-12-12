"""Verify the local web manager and its handoff to the analysis worker."""

from http.server import ThreadingHTTPServer
import json
import gzip
import struct
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from analysis.run_control.worker import process_one
from webserver.server import WorkspaceHandler
from webserver.test_support import signed_in


class WorkspaceTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.data = Path(self.folder.name)
        # These routing tests supply an explicit synthetic application context.
        default_case = patch("spec.cases.DEFAULT_CASE", "station_101")
        default_case.start()
        self.addCleanup(default_case.stop)
        reference = {"event": {"start": "2026-10-08T04:25", "end": "2026-10-08T10:25"},
                     "products": [], "models": {"itzi": {"run": {
                         "event_product": "20261008T0425_20261008T1025/radar-nearest",
                         "event_start": 9, "event_steps": 24, "infiltration": 0.0, "dtmax": 0.25}}}}
        reference_day = patch("webserver.server.STANDARD_DAY", reference)
        reference_day.start()
        self.addCleanup(reference_day.stop)
        published = self.data / "published/web/station_101"
        published.mkdir(parents=True)
        (published / "workspace.json").write_text('{"catchment":{"station":"101"}}', encoding="utf-8")
        case = self.data / "derived/itzi/station_101"
        case.mkdir(parents=True)
        (case / "case.json").write_text('{"active_cells":2,"grid":{"step":10}}', encoding="utf-8")
        viewer = self.data / "published/viewer/station_101"
        viewer.mkdir(parents=True)
        (viewer / "grid.json").write_text('{"width":2,"height":1,"west":10,"north":20,"step":10}')
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), WorkspaceHandler)
        self.server.data = self.data
        self.addCleanup(self.server.server_close)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.shutdown)
        self.base = "http://127.0.0.1:" + str(self.server.server_port)
        self.client, _ = signed_in(self.data, self.base)
        opening = patch("webserver.test_workspace.urlopen", self.client.open)
        opening.start()
        self.addCleanup(opening.stop)

    def test_routes_and_queue_handoff(self):
        with urlopen(self.base + "/") as response:
            self.assertIn(b"Burgwaldhydro", response.read())
        with urlopen(self.base + "/api/workspace") as response:
            self.assertEqual(json.load(response)["catchment"]["station"], "101")
        post = Request(self.base + "/api/jobs", b'{"case":"station_101","scenario":"synthetic",'
                       b'"settings":{"source":"radar","event_start":2,"event_steps":3,"infiltration":1.0}}',
                       headers={"Content-Type": "application/json", "Origin": self.base})
        with urlopen(post) as response:
            self.assertEqual(response.status, 202)
            queued = json.load(response)
        self.assertEqual(queued["status"], "queued")
        self.assertEqual(queued["settings"]["source"], "radar")
        self.assertEqual(queued["settings"]["event_start"], 2)

        def test_solver(command, *_):
            result = Path(command[command.index("--output") + 1])
            result.mkdir()
            (result / "summary.json").write_text('{"passed":true,"outflow_m3":1.0}', encoding="utf-8")
            return 0

        with patch("analysis.run_control.worker.execute", side_effect=test_solver):
            self.assertTrue(process_one(self.data, "grass", "itzi"))
            self.assertFalse(process_one(self.data, "grass", "itzi"))
        with urlopen(self.base + "/api/jobs") as response:
            (completed,) = json.load(response)
        self.assertEqual(completed["status"], "completed")
        self.assertTrue(completed["result"]["passed"])

    def test_infiltration_maps_use_the_saved_forecast_product_before_results(self):
        run = "b" * 32
        job = self.data / "jobs" / run
        job.mkdir(parents=True)
        product = "20261211T1200_20261213T1200/icon_forecast-triangle"
        (job / "status.json").write_text(json.dumps({
            "id": run, "case": "station_101", "status": "running",
            "settings": {"source": "event", "infiltration_method": "green_ampt", "event_product": product},
        }))
        root = self.data / "derived/events/station_101" / product / "infiltration"
        root.mkdir(parents=True)
        (root / "layers.json").write_text(json.dumps({
            "grid": {"width": 2, "height": 1, "west": 10, "north": 20, "step": 10},
            "units": {"saturated_conductivity": "mm/h"}, "parameters": {"soil": "HLNUG BFD50"},
        }))
        expected = struct.pack("<ff", 3.4, -9999)
        (root / "saturated_conductivity.f32.gz").write_bytes(gzip.compress(expected))
        with urlopen(self.base + "/api/explorer?run=" + run) as response:
            info = json.load(response)["infiltration"]
        self.assertEqual(info["layers"], ["saturated_conductivity"])
        self.assertEqual(info["parameters"]["soil"], "HLNUG BFD50")
        route = self.base + "/api/layers/saturated_conductivity/0?run=" + run
        with urlopen(route) as response:
            self.assertEqual(gzip.decompress(response.read()), expected)
        with self.assertRaises(HTTPError) as error:
            urlopen(self.base + "/api/layers/saturated_conductivity/1?run=" + run)
        self.assertEqual(error.exception.code, 400)

    def saved_parameter_product(self):
        product = "20261211T1200_20261213T1200/icon_forecast-triangle"
        root = self.data / "derived/events/station_101" / product / "infiltration"
        root.mkdir(parents=True)
        metadata = {"grid": {"width": 2, "height": 1, "west": 10, "north": 20, "step": 10},
                    "units": {"saturated_conductivity": "mm/h", "suction_deficit": "mm", "impervious_fraction": "fraction"},
                    "parameters": {"soil": "HLNUG BFD50", "private_note": "CANARY"}}
        (root / "layers.json").write_text(json.dumps(metadata))
        for key in metadata["units"]:
            (root / (key + ".f32.gz")).write_bytes(gzip.compress(struct.pack("<ff", 3.4, -9999)))
        return product, root, metadata

    def test_setup_parameter_maps_work_without_starting_a_job(self):
        product, root, metadata = self.saved_parameter_product()
        with urlopen(self.base + "/api/infiltration?product=20261008T0425_20261008T1025/radar-nearest") as response:
            preview = json.load(response)["infiltration"]
        self.assertEqual(preview["product"], product)
        self.assertEqual(preview["layers"], list(metadata["units"]))
        self.assertNotIn("CANARY", json.dumps(preview))
        self.assertFalse((self.data / "jobs").exists())
        for key in preview["layers"]:
            with urlopen(self.base + "/api/infiltration/" + key + "?product=" + product) as response:
                self.assertEqual(gzip.decompress(response.read()), struct.pack("<ff", 3.4, -9999))
        viewer = self.data / "published/viewer/station_108"
        viewer.mkdir(parents=True)
        (viewer / "grid.json").write_text(json.dumps(metadata["grid"]))
        with urlopen(self.base + "/api/infiltration?case=station_108") as response:
            self.assertIsNone(json.load(response)["infiltration"])

    def test_setup_parameter_frames_validate_grid_and_pin_the_dataset(self):
        product, root, metadata = self.saved_parameter_product()
        for path in ("/api/infiltration/saturated_conductivity?product=20261008T0425_20261008T1025/radar-nearest",
                     "/api/infiltration/water_depth?product=" + product,
                     "/api/infiltration?product=../../private"):
            with self.assertRaises(HTTPError):
                urlopen(self.base + path)
        metadata["grid"]["step"] = 20
        (root / "layers.json").write_text(json.dumps(metadata))
        with self.assertRaises(HTTPError) as error:
            urlopen(self.base + "/api/infiltration")
        self.assertEqual(error.exception.code, 400)

    def test_workspace_serves_bilingual_field_help(self):
        with urlopen(self.base + "/") as response:
            page = response.read().decode()
        for asset in ("/workspace-help.js", "/help-diagrams.js"):
            self.assertIn(f'src="{asset}"', page)
            with urlopen(self.base + asset) as response:
                self.assertEqual(response.headers.get_content_type(), "text/javascript")
        catalogs = {}
        for language in ("en", "de"):
            with urlopen(self.base + f"/help/{language}.json") as response:
                catalogs[language] = json.load(response)
            self.assertEqual(catalogs[language]["language"], language)
        english, german = (catalogs[language]["topics"] for language in ("en", "de"))
        self.assertEqual(english.keys(), german.keys())
        self.assertNotEqual(english["infiltration"]["text"], german["infiltration"]["text"])
        for translations in (english, german):
            for topic, entry in translations.items():
                self.assertTrue(all(entry[field] for field in ("title", "text", "caption")))
                if topic == "overview":
                    self.assertEqual(len(entry["workflow"]), 2)
                    for lane in entry["workflow"]:
                        self.assertTrue(lane["title"] and lane["steps"])
                        for step in lane["steps"]:
                            self.assertTrue(step["title"] and step["text"])
                            if "tab" in step:
                                self.assertIn(f'data-tab="{step["tab"]}"', page)
                else:
                    self.assertTrue(entry["labels"])
            self.assertGreaterEqual(len(translations["method-idw"]["sections"]), 3)

    def test_frames_points_and_stop_request(self):
        root = self.data / "published/viewer/station_101"
        layer = root / "radar"
        layer.mkdir(parents=True)
        (layer / "layer.json").write_text('{"times":["first","second"],"unit":"mm"}')
        for i, value in enumerate((1.25, 2.5)):
            with gzip.open(layer / f"{i:03d}.f32.gz", "wb") as handle:
                handle.write(struct.pack("<ff", -9999, value))
        with urlopen(self.base + "/api/explorer") as response:
            self.assertIsNone(json.load(response)["rainfall_checks"])
        (root / "rainfall_checks.json").write_text('{"radar":{"passed":true}}')
        output = self.data / "derived/itzi/station_101/viewer_example"
        output.mkdir()
        (output / "rainfall_check.json").write_text('{"max_difference_mm":0}')
        with urlopen(self.base + "/api/explorer") as response:
            catalog = json.load(response)
            self.assertTrue(catalog["rainfall_checks"]["radar"]["passed"])
            self.assertEqual(catalog["run_check"]["max_difference_mm"], 0)
        with urlopen(self.base + "/api/layers/radar/1") as response:
            self.assertEqual(response.headers["Content-Encoding"], "gzip")
            self.assertEqual(struct.unpack("<ff", gzip.decompress(response.read()))[1], 2.5)
        with urlopen(self.base + "/api/layers/radar/point?row=0&column=1") as response:
            self.assertEqual(json.load(response)["values"], [1.25, 2.5])
        request = Request(self.base + "/api/jobs", b'{"case":"station_101","scenario":"synthetic"}',
                          headers={"Content-Type": "application/json"})
        with urlopen(request) as response:
            identifier = json.load(response)["id"]
        request = Request(self.base + "/api/jobs/" + identifier + "/cancel", method="POST")
        with urlopen(request) as response:
            self.assertEqual(response.status, 202)
        with patch("analysis.run_control.worker.execute", side_effect=AssertionError("cancelled job started")):
            self.assertTrue(process_one(self.data, "grass", "itzi"))
        with urlopen(self.base + "/api/jobs") as response:
            self.assertEqual(json.load(response)[0]["status"], "cancelled")

    def test_standard_day_accepts_versioned_archive_event(self):
        day = "20261008T0425_20261008T1025"
        product = "radar-nearest-archive-0123456789abcdef"
        folder = self.data / "derived/events/station_101" / day / product
        (folder / "frames").mkdir(parents=True)
        (folder / "frames/layer.json").write_text('{"times":[]}')
        (folder / "product.json").write_text(json.dumps({"event": day, "product": product}))
        event = f"{day}/{product}"
        headers = {"Content-Type": "application/json", "Origin": self.base}
        with patch.dict("os.environ", {"BURGWALDHYDRO_METEO_ARCHIVE": str(self.data / "archive")}):
            with urlopen(self.base + "/api/events") as response:
                payload = json.load(response)
            self.assertTrue(payload["shared_weather"])
            self.assertEqual(payload["standard_day"]["models"]["itzi"]["run"]["event_product"], event)
            with urlopen(self.base + "/api/event/" + event) as response:
                self.assertEqual(json.load(response)["product"], product)
            body = b'{"action":"run","model":"itzi"}'
            with urlopen(Request(self.base + "/api/standard-day", body, headers)) as response:
                [job] = json.load(response)
            self.assertEqual(job["settings"]["event_product"], event)

    def test_application_without_reference_does_not_invent_a_standard_day(self):
        with patch("webserver.server.STANDARD_DAY", None):
            with urlopen(self.base + "/api/events") as response:
                self.assertIsNone(json.load(response)["standard_day"])
            request = Request(self.base + "/api/standard-day", b'{"action":"run","model":"itzi"}',
                              headers={"Content-Type":"application/json","Origin":self.base})
            with self.assertRaises(HTTPError) as error:
                urlopen(request)
            self.assertEqual(error.exception.code, 400)
            self.assertFalse((self.data / "jobs").exists())

    def test_rejects_unknown_case(self):
        for case in (b"other", b"station_999", b"station_../x"):
            request = Request(self.base + "/api/jobs", b'{"case":"' + case + b'","scenario":"synthetic"}',
                              headers={"Content-Type": "application/json"})
            with self.assertRaises(HTTPError) as error:
                urlopen(request)
            self.assertEqual(error.exception.code, 400)
            error.exception.close()
        self.assertFalse((self.data / "jobs").exists())
        with self.assertRaises(HTTPError) as error:
            urlopen(self.base + "/api/workspace?case=../../etc")
        self.assertEqual(error.exception.code, 400)
        error.exception.close()


if __name__ == "__main__":
    unittest.main()
