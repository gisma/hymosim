"""Regression: legacy transfer, one authoritative store, and analysis invalidation."""

import csv
import json
import sqlite3
from pathlib import Path
import unittest

from station_management import test_import_existing as fixtures
from station_management.import_existing import import_inventory
from station_management.migration import migrate
from station_management.projections import assignments, model_sites
from station_management.registry import Registry
from analysis.data_acquisition.monitoring_network import derive_stage
from webserver import monitoring
from spec import cases


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        fixtures.ImportTests.setUp(self)
        self.legacy = self.data / "static/monitoring_network/sensor_assignment.csv"
        self.original = {"site_id": "synthetic-101", "watercourse": "Synthetic stream", "sensor_family": "DDS75-LB",
                         "device_id": "", "reference_height_m": "0", "sensor_offset_m": "", "baro_corrected": "",
                         "valid_from_utc": "", "valid_to_utc": "", "source": "synthetic legacy evidence", "note": "Keep this note",
                         "extra_legacy_column": "Keep this too"}
        with self.legacy.open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=self.original)
            writer.writeheader(); writer.writerow(self.original)
        import_inventory(self.data, self.database, apply=True)

    def test_lossless_transfer_preserves_edits_and_is_idempotent(self):
        with Registry(self.database) as registry:
            registry.update_site("planned-synthetic-101", name="Reviewed name", longitude=8.01)
            registry.update_device("archive-synthetic-level", serial_number="CHECKED-LABEL")
        result = migrate(self.data)
        self.assertEqual((result["assignments"], result["streams"]), (1, 2))
        with Registry(self.database) as registry:
            source = next(row for row in registry.list("source_records") if row["dataset_id"].endswith("sensor_assignment.csv"))
            self.assertEqual(json.loads(source["payload_json"]), self.original)
            self.assertEqual(registry.list("assignments")[0]["reference_height_m"], 0)
            self.assertEqual(registry.get("sites", "planned-synthetic-101")["longitude"], 8.01)
            self.assertEqual(registry.get("devices", "archive-synthetic-level")["serial_number"], "CHECKED-LABEL")
            self.assertEqual(registry.list("deployments"), [])
        self.assertTrue(migrate(self.data)["already_transferred"])
        self.legacy.write_text("obsolete,not read\n")
        self.assertEqual(monitoring.network(self.data)["sites"][0]["name"], "Reviewed name")
        self.assertEqual(model_sites(self.data)[0]["longitude"], 8.01)
        item = next(row for row in monitoring.pipeline(self.data) if row["product"] == "Registry sensor assignments")
        self.assertEqual(item["status"], "incomplete")

    def prepare_binding(self):
        migrate(self.data)
        with Registry(self.database) as registry:
            registry.update_site("planned-synthetic-101", record_status="confirmed", source="Synthetic survey")
            registry.update_device("archive-synthetic-level", record_status="confirmed", source="Synthetic label inspection")
            registry.deploy("installation", "archive-synthetic-level", "planned-synthetic-101", "2025-01-01T00:00:00Z", recorded_by="Synthetic operator")
            registry.save_assignment("reviewed", "planned-synthetic-101", "DDS75-LB", stream_id="mikrotik:synthetic-level",
                                     deployment_id="installation", reference_height_m=1, valid_from_utc="2025-01-01T00:00:00Z",
                                     source="Synthetic reference measurement", record_status="confirmed")
        (self.data / "observations/mikrotik/synthetic-level.csv").write_text(
            "time_utc,device_id,family,variable,value,unit,qc\n2025-01-01T01:00:00Z,synthetic-level,DDS75-LB,distance,0.708,m,ok\n")

    def test_registry_to_analysis_and_workspace_then_withdraw_binding(self):
        self.prepare_binding()
        self.legacy.write_text("deliberately invalid legacy csv\n")
        report = derive_stage.derive(self.data)
        self.assertEqual(next(row for row in report if row["device_id"])["values"], 1)
        self.assertTrue(monitoring.stage_current(self.data))
        series = monitoring.stage_series(self.data, "planned-synthetic-101")
        self.assertEqual(series["values"], [0.292])
        self.assertEqual(monitoring.network(self.data)["sites"][0]["stage_values"], 1)
        with Registry(self.database) as registry:
            registry.close_deployment("installation", "2025-01-02T00:00:00Z", recorded_by="Synthetic operator")
        self.assertFalse(monitoring.stage_current(self.data))
        with self.assertRaisesRegex(ValueError, "outdated"):
            monitoring.stage_series(self.data, "planned-synthetic-101")
        derive_stage.derive(self.data)
        self.assertFalse((self.data / "derived/stage/planned-synthetic-101.csv").exists())
        self.assertEqual(monitoring.network(self.data)["sites"][0]["stage_values"], 0)

    def test_observation_refresh_invalidates_derived_stage(self):
        self.prepare_binding()
        derive_stage.derive(self.data)
        with (self.data / "observations/mikrotik/synthetic-level.csv").open("a") as handle:
            handle.write("2025-01-01T02:00:00Z,synthetic-level,DDS75-LB,distance,0.5,m,ok\n")
        self.assertFalse(monitoring.stage_current(self.data))

    def test_uncertain_inventory_and_day_precision_cannot_be_confirmed(self):
        migrate(self.data)
        with Registry(self.database) as registry:
            with self.assertRaisesRegex(ValueError, "Cannot confirm"):
                registry.save_assignment("bad", "planned-synthetic-101", "DDS75-LB", stream_id="mikrotik:synthetic-level",
                                         valid_from_utc="2025-01-01T00:00:00Z", record_status="confirmed")
            self.assertEqual(len(registry.list("assignments")), 1)
            registry.update_site("planned-synthetic-101", record_status="confirmed", source="Synthetic survey")
            registry.update_device("archive-synthetic-level", record_status="confirmed", source="Synthetic label")
            registry.deploy("day-only", "archive-synthetic-level", "planned-synthetic-101", "2025-01-01", recorded_by="Synthetic operator")
            with self.assertRaisesRegex(ValueError, "imprecise_deployment_time"):
                registry.save_assignment("bad", "planned-synthetic-101", "DDS75-LB", stream_id="mikrotik:synthetic-level",
                                         deployment_id="day-only", valid_from_utc="2025-01-02T00:00:00Z", record_status="confirmed", source="Synthetic record")

    def test_reference_position_change_blocks_obsolete_model_geometry(self):
        migrate(self.data)
        path = self.data / cases.DELINEATION
        path.parent.mkdir(parents=True)
        with sqlite3.connect(path) as con:
            con.execute("CREATE TABLE candidate_catchments (station_id TEXT,watercourse TEXT,drainage_group TEXT,area_km2 REAL,review TEXT,coverage_open INT,touches_terrain_edge INT,upstream_may_extend INT,shift_m REAL,evidence TEXT,longitude REAL,latitude REAL)")
            con.execute("INSERT INTO candidate_catchments VALUES ('synthetic-101','Synthetic stream','Synthetic group',1,'',0,0,0,5,'synthetic',8,50)")
        self.assertEqual(cases.register(self.data)[0]["status"], "available")
        with Registry(self.database) as registry:
            registry.update_site("planned-synthetic-101", longitude=8.01, watercourse="Updated registry watercourse")
        item = cases.register(self.data)[0]
        self.assertEqual(item["status"], "outdated")
        self.assertEqual(item["watercourse"], "Updated registry watercourse")
        with self.assertRaisesRegex(ValueError, "rebuild model geometry"):
            cases.may_prepare(self.data, "synthetic-101")

    def test_confirmed_source_windows_cannot_overlap(self):
        self.prepare_binding()
        with Registry(self.database) as registry:
            with self.assertRaisesRegex(ValueError, "overlapping"):
                registry.save_assignment("second", "planned-synthetic-101", "DDS75-LB", stream_id="mikrotik:synthetic-level",
                                         deployment_id="installation", valid_from_utc="2025-01-02T00:00:00Z", reference_height_m=0,
                                         record_status="confirmed", source="Synthetic record")


if __name__ == "__main__":
    unittest.main()
