"""Synthetic inventory examples only; no real stations or telemetry."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from station_management.__main__ import main
from station_management.registry import APPLICATION_ID, REPOSITORY, Registry, default_database, time_value


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / "private" / "stations.sqlite3"
        Registry.initialise(self.path)
        self.registry = Registry(self.path)
        self.addCleanup(self.registry.connection.close)

    def inventory(self):
        self.registry.add_site("synthetic-site-a", "Synthetic measurement site A")
        self.registry.add_site("synthetic-site-b", "Synthetic measurement site B")
        self.registry.add_device("synthetic-sensor", "Synthetic sensor", kind="sensor")

    def deploy(self, identifier="synthetic-deployment", **changes):
        values = {"device_id": "synthetic-sensor", "site_id": "synthetic-site-a",
                  "started_at": "2026-03-01T10:00:00Z", "recorded_by": "synthetic-operator"}
        values.update(changes)
        return self.registry.deploy(identifier, **values)

    def test_init_preserves_inventory_and_private_file_permissions(self):
        self.registry.add_device("synthetic-spare", "Synthetic spare", kind="sensor")
        self.assertFalse(Registry.initialise(self.path))
        self.assertEqual(len(self.registry.list("devices")), 1)
        if os.name == "posix":
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_existing_unrelated_or_future_database_is_not_modified(self):
        path = Path(self.temporary.name) / "unrelated.sqlite3"
        connection = sqlite3.connect(path)
        connection.execute("CREATE TABLE original (value TEXT)")
        connection.commit()
        connection.close()
        original = path.read_bytes()
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            Registry.initialise(path)
        self.assertEqual(path.read_bytes(), original)
        with sqlite3.connect(path) as connection:
            connection.execute(f"PRAGMA application_id = {APPLICATION_ID}")
            connection.execute("PRAGMA user_version = 999")
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            Registry(path)
        invalid = Path(self.temporary.name) / "not-sqlite"
        invalid.write_text("Synthetic unrelated file", encoding="utf-8")
        with self.assertRaises(sqlite3.DatabaseError):
            Registry.initialise(invalid)
        self.assertEqual(invalid.read_text(encoding="utf-8"), "Synthetic unrelated file")

    def test_init_refuses_repository_storage_including_symlink(self):
        with self.assertRaisesRegex(ValueError, "outside"):
            Registry.initialise(REPOSITORY / "synthetic-must-not-be-created.sqlite3")
        link = Path(self.temporary.name) / "repository-link"
        link.symlink_to(REPOSITORY, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "outside"):
            Registry.initialise(link / "synthetic-must-not-be-created.sqlite3")

    def test_stations_are_optional_and_unknown_positions_are_not_zero(self):
        independent = self.registry.add_site("synthetic-independent", "Synthetic independent logger site")
        self.assertIsNone(independent["station_id"])
        self.assertIsNone(independent["longitude"])
        self.registry.add_station("synthetic-station", "Synthetic station")
        linked = self.registry.add_site("synthetic-linked", "Synthetic linked site", station_id="synthetic-station")
        self.assertEqual(linked["station_id"], "synthetic-station")
        with self.assertRaises(sqlite3.IntegrityError):
            self.registry.add_site("synthetic-orphan", "Synthetic orphan", station_id="missing")

    def test_coordinates_require_finite_pair_and_position_method(self):
        invalid = ({"longitude": 8}, {"latitude": 50}, {"longitude": float("nan"), "latitude": 50},
                   {"longitude": 8, "latitude": float("inf")}, {"longitude": 181, "latitude": 50},
                   {"longitude": 8, "latitude": 91}, {"longitude": 8, "latitude": 50},
                   {"accuracy_m": 5}, {"longitude": 8, "latitude": 50, "position_method": "synthetic", "accuracy_m": -1})
        for values in invalid:
            with self.subTest(values=values), self.assertRaises(ValueError):
                self.registry.add_site("synthetic-invalid", "Synthetic invalid", **values)
        self.assertEqual(self.registry.list("sites"), [])
        site = self.registry.add_site("synthetic-zero", "Synthetic zero coordinate", longitude=0, latitude=0,
                                      position_method="Synthetic test coordinate", accuracy_m=0)
        self.assertEqual((site["longitude"], site["latitude"], site["accuracy_m"]), (0, 0, 0))

    def test_arbitrary_manufacturers_and_models_need_no_vendor_package(self):
        for identifier, kind, manufacturer, model in (
            ("synthetic-lorawan", "sensor", "Synthetic manufacturer", "DDS75-LB"),
            ("synthetic-ecowitt", "sensor", "Ecowitt", "Synthetic unverified model"),
            ("synthetic-logger", "logger", "Synthetic manufacturer", "Synthetic offline logger"),
            ("synthetic-unknown", "other", "", ""),
        ):
            row = self.registry.add_device(identifier, "Synthetic hardware", kind=kind,
                                            manufacturer=manufacturer, model=model)
            self.assertEqual((row["manufacturer"], row["model"]), (manufacturer, model))
        self.assertEqual(self.registry.list("deployments"), [])

    def test_current_device_metadata_can_change_without_rewriting_deployments(self):
        self.inventory()
        original = self.deploy()
        row = self.registry.update_device("synthetic-sensor", condition="needs_check", custodian="synthetic-team")
        self.assertEqual(row["condition"], "needs_check")
        self.assertEqual(self.registry.get("deployments", original["deployment_id"]), original)
        for changes in ({"gateway_id": "new"}, {"kind": "gateway"}, {"name": " "}, {"condition": "invented"}, {}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.registry.update_device("synthetic-sensor", **changes)

    def test_duplicate_identity_is_rejected_without_overwriting(self):
        original = self.registry.add_device("synthetic-sensor", "Original synthetic sensor", kind="sensor")
        with self.assertRaises(sqlite3.IntegrityError):
            self.registry.add_device("synthetic-sensor", "Replacement synthetic sensor", kind="sensor")
        self.assertEqual(self.registry.get("devices", "synthetic-sensor"), original)
        with self.assertRaises(ValueError):
            self.registry.add_device(" ", "Synthetic sensor", kind="sensor")

    def test_lorawan_gateways_have_locations_but_no_sensor_receiver_relation(self):
        self.inventory()
        sensor = self.deploy()
        self.registry.add_site("synthetic-gateway-site", "Synthetic gateway site", kind="infrastructure")
        self.registry.add_device("synthetic-gateway-a", "Synthetic gateway A", kind="gateway")
        self.registry.add_device("synthetic-gateway-b", "Synthetic gateway B", kind="gateway")
        self.registry.deploy("synthetic-gateway-install-a", "synthetic-gateway-a", "synthetic-gateway-site",
                             "2026-03-01", recorded_by="synthetic-operator")
        self.registry.close_deployment("synthetic-gateway-install-a", "2026-03-02", recorded_by="synthetic-operator")
        self.registry.deploy("synthetic-gateway-install-b", "synthetic-gateway-b", "synthetic-gateway-site",
                             "2026-03-02", recorded_by="synthetic-operator")
        self.assertEqual(self.registry.get("deployments", sensor["deployment_id"]), sensor)
        for table in ("devices", "deployments"):
            columns = {row[1] for row in self.registry.connection.execute(f"PRAGMA table_info({table})")}
            self.assertFalse({"gateway_id", "receiver_id", "hub_id"} & columns)

    def test_relocation_and_replacement_preserve_original_site_and_device(self):
        self.inventory()
        self.deploy()
        closed = self.registry.close_deployment("synthetic-deployment", "2026-03-01T11:00:00Z",
                                                recorded_by="synthetic-second-operator", source="Synthetic removal record")
        self.deploy("synthetic-relocated", site_id="synthetic-site-b", started_at="2026-03-01T12:00:00+01:00")
        self.registry.close_deployment("synthetic-relocated", "2026-03-01T12:00:00Z", recorded_by="synthetic-operator")
        self.registry.add_device("synthetic-replacement", "Synthetic replacement", kind="sensor")
        self.deploy("synthetic-replaced", device_id="synthetic-replacement", site_id="synthetic-site-b",
                    started_at="2026-03-01T12:00:00Z")
        self.assertEqual(closed["site_id"], "synthetic-site-a")
        self.assertEqual(closed["end_recorded_by"], "synthetic-second-operator")
        self.assertEqual(closed["end_source"], "Synthetic removal record")
        self.assertEqual(len(self.registry.list("deployments")), 3)
        self.assertEqual(self.registry.get("deployments", "synthetic-deployment"), closed)

    def test_device_cannot_be_in_overlapping_deployments_and_failure_rolls_back(self):
        self.inventory()
        self.deploy(ended_at="2026-03-01T12:00:00Z")
        for start, end in (("2026-03-01T09:00:00Z", "2026-03-01T11:00:00Z"),
                           ("2026-03-01T11:00:00Z", None),
                           ("2026-03-01T10:30:00Z", "2026-03-01T11:00:00Z"),
                           ("2026-03-01T09:00:00Z", "2026-03-01T13:00:00Z")):
            with self.subTest(start=start, end=end), self.assertRaisesRegex(ValueError, "overlapping"):
                self.deploy("synthetic-conflict", site_id="synthetic-site-b", started_at=start, ended_at=end)
        self.deploy("synthetic-adjacent", started_at="2026-03-01T13:00:00+01:00")
        self.assertEqual(len(self.registry.list("deployments")), 2)

    def test_multiple_independent_sensors_can_share_a_site(self):
        self.inventory()
        self.deploy()
        self.registry.add_device("synthetic-second", "Synthetic concurrent sensor", kind="sensor")
        self.deploy("synthetic-concurrent", device_id="synthetic-second")
        self.assertEqual(len(self.registry.list("deployments")), 2)

    def test_missing_reference_invalid_chronology_and_unknown_records(self):
        self.inventory()
        for changes in ({"device_id": "missing"}, {"site_id": "missing"}):
            with self.subTest(changes=changes), self.assertRaises(sqlite3.IntegrityError):
                self.deploy(**changes)
        for end in ("2026-03-01T10:00:00Z", "2026-03-01T09:00:00Z"):
            with self.assertRaisesRegex(ValueError, "after"):
                self.deploy(ended_at=end)
        with self.assertRaisesRegex(ValueError, "recorded_by"):
            self.deploy(recorded_by=" ")
        self.assertEqual(self.registry.list("deployments"), [])
        self.deploy()
        with self.assertRaises(ValueError):
            self.registry.close_deployment("synthetic-deployment", "2026-02-01", recorded_by="synthetic-operator")
        self.assertIsNone(self.registry.get("deployments", "synthetic-deployment")["ended_at"])
        self.registry.close_deployment("synthetic-deployment", "2026-03-02", recorded_by="synthetic-operator")
        with self.assertRaisesRegex(ValueError, "already closed"):
            self.registry.close_deployment("synthetic-deployment", "2026-03-03", recorded_by="synthetic-operator")
        with self.assertRaisesRegex(ValueError, "Unknown"):
            self.registry.get("devices", "missing")

    def test_calendar_days_preserve_precision_and_explicit_timezone(self):
        self.inventory()
        row = self.deploy(started_at="2026-03-29", ended_at="2026-03-30")
        self.assertEqual((row["started_at"], row["start_precision"]), ("2026-03-29", "day"))
        self.assertEqual((row["ended_at"], row["end_precision"]), ("2026-03-30", "day"))
        self.assertEqual(row["date_timezone"], "Europe/Berlin")
        self.assertEqual(row["start_utc"], "2026-03-28T23:00:00.000000Z")
        self.assertEqual(row["end_utc"], "2026-03-29T22:00:00.000000Z")
        row = self.deploy("synthetic-day-adjacent", started_at="2026-03-30")
        self.assertEqual(row["start_precision"], "day")

    def test_time_offsets_and_fractional_seconds_are_compared_chronologically(self):
        self.assertEqual(time_value("2026-01-02T01:00:00+01:00", "Europe/Berlin"),
                         time_value("2026-01-02T00:00:00Z", "Europe/Berlin"))
        self.inventory()
        self.deploy(started_at="2026-01-02T00:00:00.1Z", ended_at="2026-01-02T00:00:00.2Z")
        self.deploy("synthetic-fraction", started_at="2026-01-02T01:00:00.2+01:00")
        self.assertEqual(len(self.registry.list("deployments")), 2)

    def test_invalid_times_and_zones_are_rejected(self):
        for value in ("2026-01-01T00:00:00", "2026-02-30", "2026-01-01 00:00:00Z", "", "not-a-date",
                      "2026-01-01T00:00:00+01:99", "2026-01-01T00:00:00.1234567Z", "2026-W01-1"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                time_value(value, "Europe/Berlin")
        with self.assertRaises(ValueError):
            time_value("2026-01-01", "Synthetic/Unknown")


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / "private" / "stations.sqlite3"

    def command(self, *args):
        output, error = StringIO(), StringIO()
        with redirect_stdout(output), redirect_stderr(error):
            code = main(["--database", str(self.path), *args])
        return code, output.getvalue(), error.getvalue()

    def test_listing_does_not_create_database_or_parent_directories(self):
        code, output, error = self.command("list", "devices")
        self.assertEqual(code, 2)
        self.assertEqual(output, "")
        self.assertIn("init first", error)
        self.assertFalse(self.path.parent.exists())

    def test_complete_local_inventory_workflow_and_failed_command(self):
        commands = (("init",),
                    ("add-site", "--id", "synthetic-site", "--name", "Synthetic site"),
                    ("add-device", "--id", "synthetic-logger", "--name", "Synthetic logger", "--kind", "logger"),
                    ("deploy", "--id", "synthetic-installation", "--device-id", "synthetic-logger",
                     "--site-id", "synthetic-site", "--start", "2026-12-01T10:00:00Z", "--recorded-by", "synthetic-operator"),
                    ("close-deployment", "synthetic-installation", "--end", "2026-12-02T10:00:00Z",
                     "--recorded-by", "synthetic-operator"),
                    ("update-device", "synthetic-logger", "--condition", "needs_check"))
        for args in commands:
            with self.subTest(args=args):
                code, output, error = self.command(*args)
                self.assertEqual((code, error), (0, ""))
                self.assertIsInstance(json.loads(output), dict)
        code, output, error = self.command("list", "deployments")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output)[0]["ended_at"], "2026-12-02T10:00:00.000000Z")
        code, output, error = self.command("show", "devices", "synthetic-logger")
        self.assertEqual(json.loads(output)["condition"], "needs_check")
        code, output, error = self.command("show", "devices", "missing")
        self.assertEqual((code, output), (2, ""))
        self.assertNotIn("Traceback", error)

    def test_default_database_uses_external_data_environment(self):
        with patch.dict(os.environ, {"BURGWALDHYDRO_DATA": self.temporary.name}):
            self.assertEqual(default_database(), self.path)


if __name__ == "__main__":
    unittest.main()
