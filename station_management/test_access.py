"""Private storage, session and publication tests with synthetic records only."""

import json
import os
import sqlite3
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from station_management.accounts import Accounts, AccessError, password_hash, check_password, provision
from station_management import publication
from station_management.registry import Registry
from station_management.storage import prepare_inventory

PASSWORD = "synthetic-password-for-tests"


class AccountTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "private/access.sqlite3"
        Accounts.initialise(self.path)
        self.store = Accounts(self.path)
        self.addCleanup(self.store.connection.close)
        self.store.add_user("synthetic-admin", PASSWORD, role="admin", must_change=False)

    def test_passwords_are_salted_and_never_returned(self):
        first, second = password_hash(PASSWORD), password_hash(PASSWORD)
        self.assertNotEqual(first, second)
        self.assertNotIn(PASSWORD, first)
        self.assertTrue(check_password(PASSWORD, first))
        self.assertFalse(check_password("wrong-password", first))
        self.assertNotIn("password", json.dumps(self.store.list_users()))

    def test_session_is_hashed_expires_and_is_revoked_by_logout(self):
        token, user = self.store.login("synthetic-admin", PASSWORD, now=1000)
        self.assertEqual(self.store.resolve(token, now=1001)["role"], "admin")
        self.assertNotEqual(token, self.store.connection.execute("SELECT token_hash FROM sessions").fetchone()[0])
        with self.assertRaises(AccessError): self.store.resolve(token + "bad", now=1001)
        with self.assertRaises(AccessError): self.store.resolve(token, now=1000 + 8 * 3600)
        self.store.logout(token)
        with self.assertRaises(AccessError): self.store.resolve(token, now=1001)

    def test_role_changes_are_immediate_and_disable_or_reset_revokes_sessions(self):
        self.store.add_user("synthetic-viewer", PASSWORD, must_change=False)
        token, _ = self.store.login("synthetic-viewer", PASSWORD)
        self.store.update_user("synthetic-viewer", role="operator")
        self.assertEqual(self.store.resolve(token)["role"], "operator")
        self.store.update_user("synthetic-viewer", active=False)
        with self.assertRaises(AccessError): self.store.resolve(token)
        self.store.update_user("synthetic-viewer", active=True)
        token, _ = self.store.login("synthetic-viewer", PASSWORD)
        self.store.update_user("synthetic-viewer", password="synthetic-reset-password")
        with self.assertRaises(AccessError): self.store.resolve(token)

    def test_last_admin_is_preserved_and_password_change_revokes_old_sessions(self):
        with self.assertRaisesRegex(ValueError, "administrator"):
            self.store.update_user("synthetic-admin", active=False)
        with self.assertRaisesRegex(ValueError, "administrator"):
            self.store.update_user("synthetic-admin", role="viewer")
        token, _ = self.store.login("synthetic-admin", PASSWORD)
        with self.assertRaises(AccessError): self.store.change_password("synthetic-admin", "wrong-password", "synthetic-new-password")
        self.store.change_password("synthetic-admin", PASSWORD, "synthetic-new-password")
        with self.assertRaises(AccessError): self.store.resolve(token)
        _, user = self.store.login("synthetic-admin", "synthetic-new-password")
        self.assertFalse(user["must_change"])

    def test_login_failures_are_generic_and_limited(self):
        for _ in range(6):
            with self.assertRaisesRegex(AccessError, "Invalid username or password"):
                self.store.login("synthetic-admin", "wrong-password", now=1000)
        with self.assertRaises(AccessError) as caught: self.store.login("synthetic-admin", PASSWORD, now=1001)
        self.assertEqual(caught.exception.status, 429)
        self.store.login("synthetic-admin", PASSWORD, now=2000)

    def test_login_history_is_persistent_safe_filtered_and_paginated(self):
        self.store.add_user("synthetic-viewer", PASSWORD, must_change=False)
        token, _ = self.store.login("synthetic-admin", PASSWORD, now=1000)
        self.store.login("synthetic-viewer", PASSWORD, now=1000)
        self.store.login("synthetic-admin", PASSWORD, now=1001, event="password_change")
        first = self.store.login_history(limit=2)
        self.assertEqual([row["kind"] for row in first["events"]], ["password_change", "login"])
        second = self.store.login_history(limit=2, before=first["next_before"])
        self.assertEqual([row["username"] for row in second["events"]], ["synthetic-admin"])
        self.assertIsNone(second["next_before"])
        filtered = self.store.login_history(username="synthetic-viewer")
        self.assertEqual(len(filtered["events"]), 1)
        self.assertEqual(filtered["events"][0]["time_utc"], "1970-01-01T00:16:40Z")
        self.store.update_user("synthetic-viewer", role="operator")
        self.assertEqual(self.store.login_history(username="synthetic-viewer")["events"][0]["role"], "viewer")
        self.store.logout(token)
        with self.assertRaises(AccessError): self.store.login("synthetic-admin", "wrong-password", now=1002)
        self.assertEqual(len(self.store.login_history()["events"]), 3)
        self.assertEqual(self.store.list_users()[0]["last_login_utc"], "1970-01-01T00:16:40Z")
        result = json.dumps(self.store.login_history())
        self.assertNotIn(PASSWORD, result)
        self.assertNotIn(token, result)
        self.assertNotIn("csrf", result)
        self.assertNotIn("token_hash", result)
        with Accounts(self.path) as reopened:
            self.assertEqual(len(reopened.login_history()["events"]), 3)
        for kwargs in ({"limit": 101}, {"before": -1}, {"username": "' OR 1=1"}):
            with self.assertRaises(ValueError): self.store.login_history(**kwargs)

    def test_account_upgrade_preserves_users_sessions_and_does_not_invent_history(self):
        path = self.path.parent / "synthetic-version-one.sqlite3"
        Accounts.initialise(path)
        with Accounts(path) as old:
            old.add_user("synthetic-existing", PASSWORD, role="admin", must_change=False)
            token, _ = old.login("synthetic-existing", PASSWORD)
        with sqlite3.connect(path) as connection:
            connection.execute("DROP TABLE login_events")
            connection.execute("DROP TABLE login_recording")
            connection.execute("PRAGMA user_version=1")
        self.assertTrue(Accounts.migrate(path))
        self.assertFalse(Accounts.migrate(path))
        with Accounts(path) as updated:
            self.assertEqual(updated.resolve(token)["username"], "synthetic-existing")
            self.assertEqual(updated.login_history()["events"], [])
            self.assertIsNone(updated.list_users()[0]["last_login_utc"])
            self.assertTrue(updated.login_history()["recording_since_utc"].endswith("Z"))

    def test_session_and_login_event_are_committed_together(self):
        self.store.connection.executescript("CREATE TRIGGER reject_event BEFORE INSERT ON login_events BEGIN SELECT RAISE(ABORT,'Synthetic audit storage failure'); END;")
        with self.assertRaises(sqlite3.IntegrityError): self.store.login("synthetic-admin", PASSWORD)
        self.assertEqual(self.store.connection.execute("SELECT COUNT(*) FROM sessions").fetchone()[0], 0)
        self.assertEqual(self.store.login_history()["events"], [])

    def test_account_delete_revokes_sessions_preserves_history_and_protects_last_admin(self):
        with self.assertRaisesRegex(ValueError, "administrator"):
            self.store.delete_user("synthetic-admin")
        self.store.add_user("synthetic-delete", PASSWORD, must_change=False)
        token, _ = self.store.login("synthetic-delete", PASSWORD)
        self.assertEqual(self.store.delete_user("synthetic-delete"), {"deleted": "synthetic-delete"})
        with self.assertRaises(AccessError): self.store.resolve(token)
        self.assertNotIn("synthetic-delete", [row["username"] for row in self.store.list_users()])
        history = self.store.login_history(username="synthetic-delete")
        self.assertEqual(len(history["events"]), 1)
        self.assertIn("synthetic-delete", history["usernames"])
        with self.assertRaisesRegex(ValueError, "deleted account"):
            self.store.add_user("synthetic-delete", PASSWORD)
        with self.assertRaisesRegex(ValueError, "Unknown account"):
            self.store.delete_user("synthetic-delete")


class PublicationTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name)
        self.path = self.data / "private/stations.sqlite3"
        Registry.initialise(self.path)
        with Registry(self.path) as registry:
            registry.add_site("PRIVATE-SITE-ID", "PRIVATE-NAME", longitude=8, latitude=50, position_method="PRIVATE-METHOD", source="PRIVATE-SOURCE", description="PRIVATE-NOTES")
            registry.add_device("PRIVATE-DEVICE-ID", "PRIVATE-DEVICE-NAME", kind="sensor", serial_number="PRIVATE-SERIAL", custodian="PRIVATE-CUSTODIAN", notes="PRIVATE-DEVICE-NOTES")

    def configure(self, **changes):
        values = {"site_id": "PRIVATE-SITE-ID", "public_id": "public-river", "label": "Public river station", "enabled": True}
        publication.configure(self.path, **{**values, **changes})

    def test_default_is_private_and_public_projection_has_only_selected_fields(self):
        self.assertEqual(publication.public_catalog(self.data)["stations"], [])
        self.configure()
        publication.export(self.data)
        result = publication.public_catalog(self.data)
        self.assertEqual(result["stations"], [{"id": "public-river", "name": "Public river station", "status": "unverified"}])
        self.assertNotIn("PRIVATE", json.dumps(result))
        self.assertNotIn("PRIVATE", (self.data / "published/stations/catalog.json").read_text())

    def test_coordinates_are_separate_and_withdrawal_does_not_serve_stale_data(self):
        self.configure(release_coordinates=True)
        publication.export(self.data)
        self.assertEqual(publication.public_catalog(self.data)["stations"][0]["latitude"], 50)
        self.configure(release_coordinates=False)
        with self.assertRaisesRegex(ValueError, "awaiting"): publication.public_catalog(self.data)
        publication.export(self.data)
        self.assertNotIn("latitude", publication.public_catalog(self.data)["stations"][0])
        self.configure(enabled=False)
        self.assertEqual(publication.public_catalog(self.data)["stations"], [])

    def test_changed_site_or_tampered_file_is_not_served(self):
        self.configure(release_coordinates=True); publication.export(self.data)
        with Registry(self.path) as registry: registry.update_site("PRIVATE-SITE-ID", longitude=9)
        with self.assertRaises(ValueError): publication.public_catalog(self.data)
        publication.export(self.data)
        path = self.data / "published/stations/catalog.json"
        data = json.loads(path.read_text()); data["stations"][0]["serial_number"] = "PRIVATE-LEAK"
        path.write_text(json.dumps(data))
        with self.assertRaises(ValueError): publication.public_catalog(self.data)
        with self.assertRaisesRegex(ValueError, "stable"): self.configure(public_id="replacement-id")


class StorageTests(unittest.TestCase):
    def test_native_copy_preserves_inventory_and_bootstrap_credentials_stay_owner_only(self):
        with tempfile.TemporaryDirectory() as temporary, patch.dict(os.environ, {"XDG_STATE_HOME": str(Path(temporary) / "state")}):
            data = Path(temporary) / "data"
            legacy = data / "private/stations.sqlite3"
            Registry.initialise(legacy)
            with Registry(legacy) as registry: registry.add_device("synthetic-device", "Synthetic preserved device", kind="sensor")
            root = prepare_inventory(data)
            self.assertTrue(legacy.is_symlink())
            self.assertEqual(legacy.resolve(), root / "stations.sqlite3")
            self.assertEqual((root / "stations.sqlite3").stat().st_mode & 0o777, 0o600)
            self.assertEqual(root.stat().st_mode & 0o777, 0o700)
            with Registry(legacy) as registry: self.assertEqual(len(registry.list("devices")), 1)
            file = provision(data, root)
            self.assertEqual(file.stat().st_mode & 0o777, 0o600)
            self.assertIsNone(provision(data, root))
            with Accounts(root / "access.sqlite3") as accounts:
                self.assertEqual(accounts.list_users()[0]["must_change"], 1)
            self.assertEqual(prepare_inventory(data), root)


if __name__ == "__main__": unittest.main()
