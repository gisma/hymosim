"""Exercise an isolated Linux installation and encrypted move with synthetic data."""

import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

from install import manage, transfer
from station_management import accounts, publication, registry
from station_management.storage import native_root, prepare_inventory, workspace_lock

PASSWORD = "Synthetic account password only"
PHRASE = "Synthetic container passphrase only"


@unittest.skipUnless(shutil.which("gpg"), "GnuPG required for encrypted transfer tests")
class InstallationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="burgwald-install-test-")
        self.root = Path(self.temporary.name)
        self.environment = patch.dict(os.environ, {
            "XDG_STATE_HOME": str(self.root / "state"), "XDG_CONFIG_HOME": str(self.root / "config"),
        })
        self.environment.start()
        self.data = self.root / "old data"
        self.data.mkdir()
        self.private = prepare_inventory(self.data)
        with registry.Registry(self.private / "stations.sqlite3") as store:
            store.add_station("synthetic-station", "Synthetic private name")
            store.add_site("synthetic-site", "Synthetic site", station_id="synthetic-station")
        publication.configure(self.private / "stations.sqlite3", site_id="synthetic-site",
                              public_id="public-synthetic", label="Synthetic public name",
                              enabled=True, release_coordinates=False)
        accounts.Accounts.initialise(self.private / "access.sqlite3")
        with accounts.Accounts(self.private / "access.sqlite3") as store:
            store.add_user("synthetic-admin", PASSWORD, role="admin", must_change=False)
            self.token, _ = store.login("synthetic-admin", PASSWORD)
            store.connection.execute("INSERT INTO login_failures VALUES ('synthetic-hash', 2, 1)")
            store.connection.commit()
        self.secret = self.root / "source.env"
        self.secret.write_text("TTN_API_KEY=synthetic-secret-never-public\n", encoding="utf-8")
        self.secret.chmod(0o600)
        transfer.add_secret(self.data, self.secret, "runtime.env")
        (self.data / "static").mkdir()
        (self.data / "static/input.txt").write_text("synthetic bulk data\n", encoding="utf-8")
        self.container = self.root / "move.gpg"
        self.destination = self.root / "new data"

    def tearDown(self):
        self.environment.stop()
        self.temporary.cleanup()

    def export(self, **kwargs):
        return transfer.export_container(self.data, self.container, PHRASE, **kwargs)

    def test_roundtrip_preserves_identity_history_password_and_secret_but_not_sessions(self):
        self.export(include_data=True)
        ciphertext = self.container.read_bytes()
        self.assertNotIn(b"synthetic-secret", ciphertext)
        self.assertNotIn(b"Synthetic private name", ciphertext)
        transfer.import_container(self.destination, self.container, PHRASE)
        private = native_root(self.destination)
        with registry.Registry(private / "stations.sqlite3") as store:
            self.assertEqual(store.get("stations", "synthetic-station")["name"], "Synthetic private name")
        self.assertEqual(publication.settings(private / "stations.sqlite3"),
                         publication.settings(self.private / "stations.sqlite3"))
        with accounts.Accounts(private / "access.sqlite3") as store:
            self.assertEqual(len(store.login_history()["events"]), 1)
            self.assertEqual(store.connection.execute("SELECT COUNT(*) FROM login_failures").fetchone()[0], 0)
            with self.assertRaises(accounts.AccessError):
                store.resolve(self.token)
            store.login("synthetic-admin", PASSWORD)
        self.assertEqual((private / "secrets/runtime.env").read_bytes(), self.secret.read_bytes())
        self.assertEqual((self.destination / "static/input.txt").read_text(), "synthetic bulk data\n")
        self.assertEqual(private.stat().st_mode & 0o777, 0o700)
        self.assertEqual((private / "stations.sqlite3").stat().st_mode & 0o777, 0o600)
        self.assertFalse((private / "public-origin.txt").exists())
        self.assertFalse((self.destination / "published/stations/catalog.json").exists())
        with self.assertRaises(ValueError):
            transfer.import_container(self.destination, self.container, PHRASE)
        with accounts.Accounts(private / "access.sqlite3") as store:
            self.assertEqual(len(store.list_users()), 1)

    def test_private_only_export_omits_bulk_and_does_not_change_source_sessions(self):
        self.export()
        transfer.import_container(self.destination, self.container, PHRASE)
        self.assertFalse((self.destination / "static").exists())
        with accounts.Accounts(self.private / "access.sqlite3") as store:
            self.assertEqual(store.resolve(self.token)["role"], "admin")
        with self.assertRaises(ValueError):
            self.export()

    def test_bad_password_corruption_and_size_limit_leave_no_target(self):
        self.export()
        with self.assertRaises(ValueError):
            transfer.import_container(self.destination, self.container, "A different synthetic passphrase")
        self.assertFalse(native_root(self.destination).exists())
        content = bytearray(self.container.read_bytes())
        content[-30] ^= 0x80
        self.container.write_bytes(content)
        with self.assertRaises(ValueError):
            transfer.import_container(self.destination, self.container, PHRASE)
        self.assertFalse(self.destination.exists())
        self.container.unlink()
        self.export()
        with self.assertRaises(ValueError):
            transfer.import_container(self.destination, self.container, PHRASE, max_bytes=10240)
        self.assertFalse(self.destination.exists())

    def test_transfer_refuses_active_workspace_and_links(self):
        with workspace_lock(self.data):
            with self.assertRaises(ValueError):
                self.export()
        (self.data / "static/link").symlink_to(self.secret)
        with self.assertRaises(ValueError):
            self.export(include_data=True)
        self.assertFalse(self.container.exists())
        with self.assertRaises(ValueError):
            transfer.add_secret(self.data, self.secret, "../escape")
        self.secret.chmod(0o644)
        with self.assertRaises(ValueError):
            transfer.add_secret(self.data, self.secret, "other.env")

    def test_authenticated_container_cannot_traverse_or_replace_existing_data(self):
        payload = io.BytesIO()
        manifest = {"format": transfer.FORMAT, "version": 1, "sessions_included": False,
                    "files": {"private/stations.sqlite3": {}, "data/../../escaped": {}}}
        with tarfile.open(fileobj=payload, mode="w") as archive:
            metadata = json.dumps(manifest).encode()
            info = tarfile.TarInfo("manifest.json")
            info.size = len(metadata)
            archive.addfile(info, io.BytesIO(metadata))
        with transfer.scratch(self.root / "scratch") as work:
            with transfer.gpg_process(work, PHRASE, encrypt=True) as process:
                encrypted, _ = process.communicate(payload.getvalue())
        self.container.write_bytes(encrypted)
        with self.assertRaises(ValueError):
            transfer.import_container(self.destination, self.container, PHRASE)
        self.assertFalse((self.root / "escaped").exists())
        self.assertFalse(native_root(self.destination).exists())

    def test_fresh_setup_and_imported_setup_start_real_loopback_webserver(self):
        self.export()
        transfer.import_container(self.destination, self.container, PHRASE)
        config = self.root / "configuration/installation.json"
        result = subprocess.run([sys.executable, "-B", "-m", "install.manage", "--config", str(config),
                                 "setup", "--profile", "workspace", "--data", str(self.destination),
                                 "--services", "none"], cwd=manage.REPOSITORY, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        value = manage.load_config(config)
        self.assertEqual(manage.runtime_environment(value)["TTN_API_KEY"], "synthetic-secret-never-public")
        # Select a free ephemeral port, passed directly to the real application.
        with tempfile.TemporaryFile() as log:
            process = subprocess.Popen([sys.executable, "-B", "-m", "webserver.server",
                                        "--data", str(self.destination), "--port", "0"],
                                       cwd=manage.REPOSITORY, stdout=log, stderr=log)
            try:
                port = None
                for _ in range(100):
                    log.seek(0)
                    import re
                    match = re.search(rb"http://127\.0\.0\.1:(\d+)/", log.read())
                    if match:
                        port = int(match[1]); break
                    if process.poll() is not None:
                        break
                    time.sleep(0.05)
                log.seek(0)
                self.assertIsNotNone(port, log.read().decode())
                with urlopen(f"http://127.0.0.1:{port}/login") as response:
                    self.assertEqual(response.status, 200)
                with self.assertRaises(HTTPError) as response:
                    urlopen(f"http://127.0.0.1:{port}/api/accounts/activity")
                self.assertEqual(response.exception.code, 401)
                with self.assertRaises(ValueError):
                    transfer.export_container(self.destination, self.root / "active.gpg", PHRASE)
            finally:
                process.terminate()
                process.wait(timeout=10)
        self.assertFalse((native_root(self.destination) / "initial-admin-password.txt").exists())
        fresh = self.root / "fresh data"
        fresh_config = self.root / "fresh config/installation.json"
        result = subprocess.run([sys.executable, "-B", "-m", "install.manage", "--config", str(fresh_config),
                                 "setup", "--profile", "workspace", "--data", str(fresh), "--services", "prepare"],
                                cwd=manage.REPOSITORY, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertTrue((native_root(fresh) / "initial-admin-password.txt").exists())
        self.assertEqual(fresh_config.stat().st_mode & 0o777, 0o600)
        self.assertEqual(len(list((self.root / "config/systemd/user").glob("*.service"))), 1)

    def test_plan_is_read_only_and_units_escape_paths(self):
        config = self.root / "planned/config.json"
        data = self.root / "planned/data"
        result = subprocess.run([sys.executable, "-B", "-m", "install.manage", "--config", str(config),
                                 "plan", "--data", str(data)], cwd=manage.REPOSITORY, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(config.exists())
        self.assertFalse(data.exists())
        self.assertIn("r-cran-data.table", result.stdout)
        self.assertEqual(manage.quote_unit('space % "$variable'), '"space %% \\"$$variable"')
        value = {"data": str(data), "profile": "workspace", "python": sys.executable}
        unit = next(iter(manage.unit_files(value, config).values()))
        self.assertIn(f"WorkingDirectory={manage.REPOSITORY}\n", unit)
        self.assertIn("UMask=0077", unit)
        self.assertNotIn("pkill", unit)

    def test_prepare_repairs_only_the_previous_working_directory_format(self):
        config = {"data": str(self.data), "profile": "workspace", "python": sys.executable}
        path = self.root / "configuration/installation.json"
        unit, content = next(iter(manage.unit_files(config, path).items()))
        unit.parent.mkdir(parents=True)
        old_content = content.replace(f"WorkingDirectory={manage.unit_value(manage.REPOSITORY)}\n",
                                      f"WorkingDirectory={manage.quote_unit(manage.REPOSITORY)}\n")
        unit.write_text(old_content)
        manage.services(config, path, "prepare")
        self.assertEqual(unit.read_text(), content)
        unit.write_text(old_content.replace("RestartSec=20", "RestartSec=30"))
        with self.assertRaisesRegex(ValueError, "different settings"):
            manage.services(config, path, "prepare")


if __name__ == "__main__":
    unittest.main()
