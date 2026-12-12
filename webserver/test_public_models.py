import gzip
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import struct
import sqlite3
import tempfile
import threading
import unittest
from urllib.request import urlopen
from urllib.error import HTTPError
from station_management.accounts import Accounts
from webserver import public_models
from webserver.server import WorkspaceHandler


class PublicModelTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.data=Path(self.temp.name);self.run="a"*32
        self.result=self.data/"jobs"/self.run/"result";(self.result/"water_depth").mkdir(parents=True)
        self.settings={"model":"itzi","source":"event","event_product":"20260101T0000_20260101T0100/radar-nearest","infiltration":2}
        self.job={"id":self.run,"case":"station_101","status":"completed","settings":self.settings,"updated_at":"2026-01-01T01:00:00Z","private_note":"CANARY"}
        (self.result.parent/"status.json").write_text(json.dumps(self.job))
        (self.result/"summary.json").write_text(json.dumps({"settings":self.settings,"passed":True,"private_path":"CANARY"}))
        product=self.data/"derived/events/station_101"/self.settings["event_product"];product.mkdir(parents=True)
        self.product=product/"product.json"
        self.product.write_text(json.dumps({"source":"radar","provenance":{"provider":public_models.PROVIDERS["radar"],"secret":"CANARY"}}))
        viewer=self.data/"published/viewer/station_101";viewer.mkdir(parents=True)
        (viewer/"grid.json").write_text(json.dumps({"width":2,"height":1,"west":400000,"north":5600000,"step":10,"private_note":"CANARY"}))
        (self.result/"water_depth/layer.json").write_text(json.dumps({"times":["2026-01-01T00:05:00Z"],"unit":"CANARY","title":"CANARY"}))
        (self.result/"water_depth/000.f32.gz").write_bytes(gzip.compress(struct.pack("<ff",.1,.2)))

    def test_projection_and_layers_exclude_private_metadata(self):
        result=public_models.detail(self.data,self.run)
        self.assertNotIn("CANARY",json.dumps(result))
        self.assertEqual(result["layers"]["water_depth"]["unit"],"m")
        self.assertEqual(len(gzip.decompress(public_models.frame(self.data,self.run,"water_depth",0))),8)
        self.assertNotIn("CANARY",json.dumps(public_models.point(self.data,self.run,0,1)))

    def test_private_mixed_and_unknown_sources_are_not_public(self):
        for record in ({"source":"mikrotik","provenance":{"provider":"DWD"}},
                       {"source":"radar","provenance":{"provider":public_models.PROVIDERS["radar"]},"private_inputs":True},
                       {"source":"radar","provenance":{"provider":"private DWD sensor"}}):
            self.product.write_text(json.dumps(record))
            self.assertEqual(public_models.listing(self.data)["runs"],[])

    def test_prepared_display_maps_preserve_bounds_without_exposing_metadata(self):
        root = self.result / "rain_gross_hourly"
        root.mkdir()
        metadata = {"times": ["2026-01-01T01:00:00Z"], "unit": "mm / interval",
                    "bounds": [["2026-01-01T00:00:00Z", "2026-01-01T01:00:00Z"]],
                    "start_utc": "2026-01-01T00:00:00Z", "end_utc": "2026-01-01T01:00:00Z",
                    "range": [1, 2], "private_path": "CANARY"}
        (root / "layer.json").write_text(json.dumps(metadata))
        (root / "000.f32.gz").write_bytes(gzip.compress(struct.pack("<ff", 1, 2)))
        detail = public_models.detail(self.data, self.run)
        self.assertNotIn("CANARY", json.dumps(detail))
        self.assertEqual(detail["layers"]["rain_gross_hourly"]["bounds"], metadata["bounds"])
        self.assertEqual(struct.unpack("<ff", gzip.decompress(public_models.frame(self.data, self.run, "rain_gross_hourly", 0))), (1, 2))
        self.assertNotIn("rain_gross_hourly", public_models.point(self.data, self.run, 0, 0)["layers"])
        metadata["bounds"] = [["not-a-date", "2026-01-01T01:00:00Z"]]
        (root / "layer.json").write_text(json.dumps(metadata))
        with self.assertRaisesRegex(ValueError, "bounds"):
            public_models.detail(self.data, self.run)

    def test_overview_exposes_only_the_admitted_catchment_geometry(self):
        domain = self.data/"derived/domain/101"
        domain.mkdir(parents=True)
        points = [(400000.,5600000.),(400020.,5600000.),(400020.,5599990.),(400000.,5600000.)]
        blob = (b"GP"+bytes([0,1])+struct.pack("<i",25832)
                +struct.pack("<BIII",1,3,1,len(points))
                +b"".join(struct.pack("<dd",*point) for point in points))
        path = domain/"domain.gpkg"
        with sqlite3.connect(path) as db:
            db.execute("CREATE TABLE gpkg_geometry_columns (table_name, column_name, srs_id)")
            db.execute("INSERT INTO gpkg_geometry_columns VALUES ('catchment','geom',25832)")
            db.execute("CREATE TABLE catchment (geom BLOB, private_note)")
            db.execute("INSERT INTO catchment VALUES (?,'CANARY')",(blob,))
            db.execute("CREATE TABLE measurement_site (private_note)")
            db.execute("INSERT INTO measurement_site VALUES ('CANARY')")
        result = public_models.detail(self.data,self.run)
        self.assertEqual(result["catchment_geometry"]["type"],"Polygon")
        self.assertEqual(result["catchment_geometry"]["coordinates"][0][1],[400020.,5600000.])
        self.assertNotIn("CANARY",json.dumps(result))
        self.assertNotIn("catchment_geometry",public_models.detail(self.data,self.run,include_geometry=False))
        with sqlite3.connect(path) as db:
            db.execute("UPDATE gpkg_geometry_columns SET srs_id=4326")
        self.assertIsNone(public_models.detail(self.data,self.run)["catchment_geometry"])
        self.job["private_inputs"]=True
        (self.result.parent/"status.json").write_text(json.dumps(self.job))
        self.assertEqual(public_models.listing(self.data)["runs"],[])
        with self.assertRaises(ValueError):public_models.detail(self.data,self.run)

    def test_weather_check_does_not_claim_a_new_model_result(self):
        self.product.write_text(json.dumps({"source":"icon_forecast",
            "forecast_reference_time_utc":"2026-01-01T00:00:00Z",
            "provenance":{"provider":public_models.PROVIDERS["icon_forecast"]}}))
        status = self.data/"operations/forecast-status.json"
        status.parent.mkdir()
        status.write_text(json.dumps({"state":"ready", "updated_utc":"2026-01-01T09:05:00Z",
            "forecast_reference_time_utc":"2026-01-01T09:00:00Z",
            "trigger_metrics":{"station_101":{"triggered":False}},
            "runs":{"private-case":"CANARY"}, "last_error":"CANARY"}))
        listing = public_models.listing(self.data)
        operation = listing["operational"]
        self.assertNotIn("CANARY",json.dumps(listing))
        self.assertTrue(operation["below_rain_threshold"])
        self.assertEqual(operation["forecast_reference_time_utc"],"2026-01-01T09:00:00Z")
        self.assertEqual(operation["latest_public_model_runs"][0]["forecast_reference_time_utc"],"2026-01-01T00:00:00Z")
        self.job["private_inputs"] = True
        (self.result.parent/"status.json").write_text(json.dumps(self.job))
        self.assertEqual(public_models.listing(self.data)["operational"]["latest_public_model_runs"],[])

    def test_archived_lisflood_results_are_not_available(self):
        self.settings["model"]="lisflood_fp"
        self.job["settings"]=self.settings
        (self.result.parent/"status.json").write_text(json.dumps(self.job))
        self.assertEqual(public_models.listing(self.data)["runs"],[])
        with self.assertRaises(ValueError):
            public_models.detail(self.data,self.run)

    def test_unfinished_and_oversized_frames_are_rejected(self):
        self.job["status"]="running";(self.result.parent/"status.json").write_text(json.dumps(self.job))
        self.assertFalse(public_models.listing(self.data)["runs"])
        self.job["status"]="completed";(self.result.parent/"status.json").write_text(json.dumps(self.job))
        (self.result/"water_depth/000.f32.gz").write_bytes(gzip.compress(b"x"*9))
        with self.assertRaises(ValueError):public_models.frame(self.data,self.run,"water_depth",0)

    def test_public_http_and_private_api_boundary(self):
        display = self.result / "rain_gross_30min"
        display.mkdir()
        (display / "layer.json").write_text(json.dumps({"times": ["2026-01-01T00:30:00Z"],
            "unit": "mm / interval", "bounds": [["2026-01-01T00:00:00Z", "2026-01-01T00:30:00Z"]]}))
        (display / "000.f32.gz").write_bytes(gzip.compress(struct.pack("<ff", 1, 2)))
        Accounts.initialise(self.data/"private/access.sqlite3")
        server=ThreadingHTTPServer(("127.0.0.1",0),WorkspaceHandler);server.data=self.data
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            base="http://127.0.0.1:"+str(server.server_port)
            for path in ("/models","/model-display.js","/api/public/models",f"/api/public/models/{self.run}", f"/api/public/models/{self.run}/frame/rain_gross_30min/0"):
                with urlopen(base+path) as response:self.assertEqual(response.status,200)
            with self.assertRaises(HTTPError) as error:urlopen(base+"/api/stations")
            self.assertEqual(error.exception.code,401)
            with self.assertRaises(HTTPError):urlopen(base+f"/api/public/models/{self.run}/download/netcdf")
        finally:
            server.shutdown();server.server_close();thread.join()
