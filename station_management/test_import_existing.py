"""Synthetic import, review and schema-upgrade fixtures; no real hardware."""

import csv
from pathlib import Path
import sqlite3
import tempfile
import unittest

from station_management.import_existing import import_inventory
from station_management.registry import APPLICATION_ID, Registry


class ImportTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.data = Path(temporary.name)
        self.database = self.data / "private/stations.sqlite3"
        planned = self.data / "static/monitoring_network/planned_stations.gpkg"
        planned.parent.mkdir(parents=True)
        with sqlite3.connect(planned) as connection:
            connection.execute("CREATE TABLE gpkg_contents (table_name TEXT, srs_id INTEGER)")
            connection.execute("INSERT INTO gpkg_contents VALUES ('planned_stations', 4326)")
            connection.execute("CREATE TABLE planned_stations (station_id TEXT, longitude REAL, latitude REAL, watercourse TEXT, drainage_group TEXT, radar INTEGER, pressure INTEGER, hobo INTEGER)")
            connection.execute("INSERT INTO planned_stations VALUES ('synthetic-101', 8, 50, 'Synthetic stream', 'Synthetic group', 1, 1, 1)")
        observations = self.data / "observations/mikrotik"
        observations.mkdir(parents=True)
        with (observations / "coverage.csv").open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=["device_id", "family", "first_utc", "last_utc", "uplinks"])
            writer.writeheader()
            for name, family in (("synthetic-level", "DDS75-LB"), ("synthetic-pressure", "PS-LB")):
                writer.writerow(dict(device_id=name, family=family, first_utc="2025-01-01T00:00:00Z", last_utc="2025-01-02T00:00:00Z", uplinks="2"))
                (observations / (name + ".csv")).write_text("device_id,family\n" + name + "," + family + "\n")

    def test_dry_run_does_not_create_database(self):
        report = import_inventory(self.data, self.database)
        self.assertEqual(report["candidates"], {"stations": 1, "sites": 1, "devices": 2})
        self.assertFalse(self.database.exists())

    def test_import_preserves_uncertainty_no_assignments_and_no_phantom_hobo(self):
        report = import_inventory(self.data, self.database, apply=True)
        self.assertEqual(report["created"], 4)
        with Registry(self.database) as registry:
            self.assertEqual(registry.list("deployments"), [])
            self.assertEqual(registry.list("sites")[0]["record_status"], "planned")
            self.assertTrue(all(row["record_status"] == "unverified" for row in registry.list("devices")))
            self.assertEqual({row["model"] for row in registry.list("devices")}, {"DDS75-LB", "PS-LB"})
            self.assertEqual(registry.connection.execute("SELECT count(*) FROM import_records").fetchone()[0], 4)
            registry.update_device("archive-synthetic-level", serial_number="SYNTHETIC-CHECKED-LABEL", source="Synthetic field record")
            registry.update_site("planned-synthetic-101", record_status="confirmed", source="Synthetic survey")
        rerun = import_inventory(self.data, self.database, apply=True)
        self.assertEqual((rerun["created"], rerun["preserved"]), (0, 4))
        with Registry(self.database) as registry:
            self.assertEqual(registry.get("devices", "archive-synthetic-level")["serial_number"], "SYNTHETIC-CHECKED-LABEL")
            self.assertEqual(registry.get("sites", "planned-synthetic-101")["record_status"], "confirmed")

    def test_collision_rolls_back_the_whole_import(self):
        Registry.initialise(self.database)
        with Registry(self.database) as registry:
            registry.add_device("archive-synthetic-level", "Existing synthetic record", kind="sensor")
        with self.assertRaises(sqlite3.IntegrityError):
            import_inventory(self.data, self.database, apply=True)
        with Registry(self.database) as registry:
            self.assertEqual(registry.list("stations"), [])
            self.assertEqual(registry.list("sites"), [])
            self.assertEqual(len(registry.list("devices")), 1)
            self.assertEqual(registry.connection.execute("SELECT count(*) FROM import_records").fetchone()[0], 0)

    def test_inconsistent_evidence_is_rejected_before_writing(self):
        source = self.data / "observations/mikrotik/synthetic-level.csv"
        source.write_text("device_id,family\nwrong-device,wrong-family\n")
        with self.assertRaisesRegex(ValueError, "inconsistent"):
            import_inventory(self.data, self.database, apply=True)
        self.assertFalse(self.database.exists())

    def test_unnumbered_planning_point_is_preserved_without_inventing_a_station(self):
        path = self.data / "static/monitoring_network/planned_stations.gpkg"
        with sqlite3.connect(path) as connection:
            connection.execute("INSERT INTO planned_stations VALUES (NULL, 9, 51, 'Synthetic unnamed point', 'Synthetic group', 0, 0, 0)")
        report = import_inventory(self.data, self.database, apply=True)
        self.assertEqual(report["candidates"], {"stations": 1, "sites": 2, "devices": 2})
        with Registry(self.database) as registry:
            sites = registry.list("sites")
            unnamed = next(row for row in sites if row["station_id"] is None)
            self.assertIn("Unnumbered", unnamed["name"])
            self.assertIn("source_row=2", unnamed["source"])
            self.assertEqual(unnamed["site_id"], "planned-source-row-2")
            self.assertEqual(len(registry.list("stations")), 1)

    def test_planning_site_needs_review_and_position_history_cannot_be_moved(self):
        import_inventory(self.data, self.database, apply=True)
        with Registry(self.database) as registry:
            with self.assertRaisesRegex(ValueError, "planned"):
                registry.deploy("synthetic-deployment", "archive-synthetic-level", "planned-synthetic-101", "2026-01-01", recorded_by="synthetic-operator")
            with self.assertRaisesRegex(ValueError, "source"):
                registry.add_site("synthetic-confirmed", "Synthetic site", record_status="confirmed")
            registry.update_site("planned-synthetic-101", record_status="confirmed", source="Synthetic survey", longitude=8.01)
            registry.deploy("synthetic-deployment", "archive-synthetic-level", "planned-synthetic-101", "2026-01-01", recorded_by="synthetic-operator")
            with self.assertRaisesRegex(ValueError, "history"):
                registry.update_site("planned-synthetic-101", longitude=9)
            self.assertEqual(registry.get("sites", "planned-synthetic-101")["longitude"], 8.01)
            registry.update_site("planned-synthetic-101", description="Completed synthetic installation notes")
            with self.assertRaisesRegex(ValueError, "source"):
                registry.update_device("archive-synthetic-level", record_status="confirmed", source="")
            registry.update_device("archive-synthetic-level", record_status="confirmed", source="Synthetic label inspection")

    def test_version_one_upgrade_preserves_existing_data_and_is_explicit(self):
        path = self.data / "version-one.sqlite3"
        with sqlite3.connect(path) as connection:
            connection.executescript("""
                CREATE TABLE devices (device_id TEXT PRIMARY KEY, name TEXT);
                CREATE TABLE sites (site_id TEXT PRIMARY KEY, name TEXT, station_id TEXT);
                INSERT INTO devices VALUES ('synthetic-old-device', 'Original synthetic name');
                INSERT INTO sites VALUES ('synthetic-old-site', 'Original synthetic location', NULL);
            """)
            connection.execute(f"PRAGMA application_id = {APPLICATION_ID}")
            connection.execute("PRAGMA user_version = 1")
        with self.assertRaisesRegex(ValueError, "migrate"):
            Registry(path)
        self.assertTrue(Registry.migrate(path))
        self.assertFalse(Registry.migrate(path))
        with Registry(path) as registry:
            row = registry.get("devices", "synthetic-old-device")
            self.assertEqual(row["name"], "Original synthetic name")
            self.assertEqual(row["record_status"], "unverified")
            self.assertEqual(registry.get("sites", "synthetic-old-site")["name"], "Original synthetic location")


if __name__ == "__main__":
    unittest.main()
