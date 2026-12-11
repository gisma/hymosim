"""Authenticated HTTP permissions and public-data boundaries, synthetic data only."""

from http.server import ThreadingHTTPServer
from http.cookies import SimpleCookie
import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, build_opener

from station_management.accounts import Accounts
from station_management.registry import Registry
from webserver.server import WorkspaceHandler
from webserver.test_support import PASSWORD, signed_in
from webserver import access


class AccessWebTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.data = Path(temporary.name)
        Registry.initialise(self.data / "private/stations.sqlite3")
        with Registry(self.data / "private/stations.sqlite3") as registry:
            registry.add_site("PRIVATE-SITE", "PRIVATE-NAME", longitude=8, latitude=50, position_method="PRIVATE-GNSS", source="PRIVATE-SOURCE", description="PRIVATE-NOTE")
            registry.add_device("PRIVATE-DEVICE", "PRIVATE-DEVICE-NAME", kind="sensor", serial_number="PRIVATE-SERIAL", notes="PRIVATE-SECRET")
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), WorkspaceHandler)
        self.server.data = self.data
        self.addCleanup(self.server.server_close)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True); thread.start()
        self.addCleanup(self.server.shutdown)
        self.base = "http://127.0.0.1:" + str(self.server.server_port)
        self.admin, _ = signed_in(self.data, self.base)
        self.operator, _ = signed_in(self.data, self.base, username="synthetic-operator", role="operator")
        self.viewer, _ = signed_in(self.data, self.base, username="synthetic-viewer", role="viewer")
        self.anonymous = build_opener()

    def request(self, route, body=None, *, client=None, headers=None):
        request = Request(self.base + route, None if body is None else json.dumps(body).encode(),
                          headers={"Content-Type": "application/json", "Origin": self.base, **(headers or {})})
        try: response = (client or self.anonymous).open(request)
        except HTTPError as error: response = error
        with response:
            raw = response.read()
            return response.status, json.loads(raw) if response.headers.get_content_type() == "application/json" else raw.decode(), response.headers

    def test_anonymous_cannot_read_any_internal_data_or_queue_work(self):
        for route in ("/api/stations", "/api/network", "/api/devices", "/api/jobs", "/api/pipeline", "/api/accounts/activity", "/download/domain-manifest"):
            with self.subTest(route=route): self.assertEqual(self.request(route)[0], 401)
        self.assertEqual(self.request("/api/tasks", {"task": "sensor_fetch"})[0], 401)
        status, page, _ = self.request("/stations")
        self.assertEqual(status, 200)
        self.assertIn('id="login-form"', page)
        self.assertNotIn("PRIVATE", page)

    def test_roles_and_csrf_are_enforced_on_direct_requests(self):
        self.assertEqual(self.request("/api/stations", client=self.viewer)[0], 200)
        body = {"device_id": "new-private-device", "name": "Private test device", "kind": "sensor"}
        self.assertEqual(self.request("/api/stations/add-device", body, client=self.viewer)[0], 403)
        self.assertEqual(self.request("/api/stations/add-device", body, client=self.operator)[0], 201)
        self.assertEqual(self.request("/api/accounts", client=self.operator)[0], 403)
        self.assertEqual(self.request("/api/stations/publication", {}, client=self.operator)[0], 403)
        self.assertEqual(self.request("/api/stations/add-device", body, client=self.admin, headers={"X-CSRF-Token": "wrong"})[0], 403)
        status, result, _ = self.request("/api/accounts", client=self.admin)
        self.assertEqual(status, 200)
        self.assertNotIn("password", json.dumps(result))

    def test_forecast_settings_are_admin_only_validated_and_do_not_launch_jobs(self):
        from analysis.run_control.operational import DEFAULT_POLICY
        from spec.job_protocol import store
        root = self.data / "operations"
        root.mkdir()
        config = {"schema_version": 1, "enabled": True, "horizon_hours": 48, "poll_minutes": 60,
                  "cases": ["station_101", "station_108"], "scheduler": "cron", "run_policy": DEFAULT_POLICY,
                  "retention_days": 7, "retention_scope": "automatic"}
        store(root / "forecast.json", config)
        for client in (self.viewer, self.operator):
            self.assertEqual(self.request("/api/operations/forecast", client=client)[0], 403)
            self.assertEqual(self.request("/api/operations/forecast", {}, client=client)[0], 403)
        status, settings, _ = self.request("/api/operations/forecast", client=self.admin)
        self.assertEqual(status, 200)
        body = {"revision": settings["revision"], "enabled": False, "daily_hour": 3, "heavy_check_hours": 3,
                "threshold_1h_mm": 15, "threshold_6h_mm": 20, "retention_days": 7, "itzi_threads": 4}
        self.assertEqual(self.request("/api/operations/forecast", body, client=self.admin, headers={"X-CSRF-Token": "wrong"})[0], 403)
        self.assertEqual(self.request("/api/operations/forecast", {**body, "retention_days": 0}, client=self.admin)[0], 400)
        self.assertEqual(self.request("/api/operations/forecast", body, client=self.admin)[0], 200)
        self.assertFalse(json.loads((root / "forecast.json").read_text())["enabled"])
        self.assertEqual(self.request("/api/operations/forecast", body, client=self.admin)[0], 400)
        self.assertFalse((self.data / "jobs").exists())
        self.assertFalse((self.data / "tasks").exists())

    def test_login_monitor_is_admin_only_and_returns_only_safe_event_fields(self):
        for client in (self.operator, self.viewer):
            self.assertEqual(self.request("/api/accounts/activity", client=client)[0], 403)
        status, history, _ = self.request("/api/accounts/activity", client=self.admin)
        self.assertEqual(status, 200)
        self.assertEqual({event["username"] for event in history["events"]}, {"synthetic-admin", "synthetic-operator", "synthetic-viewer"})
        self.assertTrue(history["recording_since_utc"].endswith("Z"))
        self.assertEqual(set(history["events"][0]), {"event_id", "username", "time_utc", "role", "kind"})
        self.assertEqual(len(self.request("/api/accounts/activity?username=synthetic-viewer", client=self.admin)[1]["events"]), 1)
        self.assertEqual(self.request("/api/accounts/activity?before=bad", client=self.admin)[0], 400)
        self.assertEqual(self.request("/api/accounts/activity?username=invalid%20name", client=self.admin)[0], 400)
        for secret in (PASSWORD, "csrf", "token_hash", "PRIVATE-SECRET"):
            self.assertNotIn(secret, json.dumps(history))
        with Accounts(self.data / "private/access.sqlite3") as accounts:
            accounts.add_user("synthetic-second-admin", PASSWORD, role="admin", must_change=False)
            accounts.update_user("synthetic-admin", role="viewer")
        self.assertEqual(self.request("/api/accounts/activity", client=self.admin)[0], 403)

    def test_only_admin_can_delete_accounts_and_history_survives(self):
        body = {"username": "synthetic-viewer"}
        for client in (self.operator, self.viewer):
            self.assertEqual(self.request("/api/accounts/delete", body, client=client)[0], 403)
        self.assertEqual(self.request("/api/accounts/delete", body, client=self.admin, headers={"X-CSRF-Token": "wrong"})[0], 403)
        self.assertEqual(self.request("/api/accounts/delete", {"username": "synthetic-admin"}, client=self.admin)[0], 400)
        self.assertEqual(self.request("/api/accounts/delete", body, client=self.admin)[0], 201)
        self.assertEqual(self.request("/api/stations", client=self.viewer)[0], 401)
        users = self.request("/api/accounts", client=self.admin)[1]["users"]
        self.assertNotIn("synthetic-viewer", [row["username"] for row in users])
        history = self.request("/api/accounts/activity?username=synthetic-viewer", client=self.admin)[1]
        self.assertEqual(len(history["events"]), 1)
        self.assertIn("synthetic-viewer", history["usernames"])

    def test_public_responses_and_files_omit_all_private_fields_and_withdraw_immediately(self):
        self.assertEqual(self.request("/api/public/stations")[1]["stations"], [])
        body = {"site_id": "PRIVATE-SITE", "public_id": "public-river", "label": "Public station", "enabled": True}
        self.assertEqual(self.request("/api/stations/publication", body, client=self.admin)[0], 201)
        status, result, _ = self.request("/api/public/stations")
        self.assertEqual(status, 200)
        self.assertEqual(result["stations"], [{"id": "public-river", "name": "Public station", "status": "unverified"}])
        self.assertNotIn("PRIVATE", json.dumps(result))
        self.assertNotIn("PRIVATE", (self.data / "published/stations/catalog.json").read_text())
        body.update(release_coordinates=True)
        self.request("/api/stations/publication", body, client=self.admin)
        self.assertIn("latitude", self.request("/api/public/stations")[1]["stations"][0])
        body.update(enabled=False)
        self.request("/api/stations/publication", body, client=self.admin)
        self.assertEqual(self.request("/api/public/stations")[1]["stations"], [])
        self.assertEqual(self.request("/public")[0], 200)

    def test_first_password_change_and_disabled_account(self):
        client, user = signed_in(self.data, self.base, username="synthetic-new-user", role="operator", must_change=True)
        self.assertEqual(self.request("/api/stations", client=client)[0], 403)
        self.assertTrue(self.request("/api/auth/me", client=client)[1]["must_change"])
        status, changed, headers = self.request("/api/auth/change-password", {"current_password": PASSWORD, "new_password": "synthetic-new-private-password"}, client=client)
        self.assertEqual(status, 200)
        self.assertFalse(changed["must_change"])
        self.assertIn("HttpOnly", headers["Set-Cookie"])
        self.assertIn("SameSite=Strict", headers["Set-Cookie"])
        client.addheaders = [("X-CSRF-Token", changed["csrf"])]
        self.assertEqual(self.request("/api/stations", client=client)[0], 200)
        with Accounts(self.data / "private/access.sqlite3") as accounts:
            accounts.update_user("synthetic-new-user", active=False)
        self.assertEqual(self.request("/api/stations", client=client)[0], 401)

    def test_https_origin_login_and_role_permissions_for_every_user(self):
        origin = "https://burgwaldhydro.spatialmodeling.org"
        self.server.public_origin = access.public_origin(origin)
        for username, role in (("synthetic-admin", "admin"), ("synthetic-operator", "operator"), ("synthetic-viewer", "viewer")):
            with self.subTest(role=role):
                status, user, headers = self.request("/api/auth/login", {"username": username, "password": PASSWORD}, headers={"Origin": origin})
                self.assertEqual(status, 200)
                self.assertEqual(user["role"], role)
                self.assertIn("Secure", headers["Set-Cookie"])
                self.assertIn("HttpOnly", headers["Set-Cookie"])
                self.assertIn("SameSite=Strict", headers["Set-Cookie"])
                cookie = SimpleCookie(headers["Set-Cookie"])
                # The fixture connects to a plain loopback backend as a proxy
                # would; copy only its synthetic cookie for backend requests.
                token = next(iter(cookie.values()))
                authenticated = {"Origin": origin, "Cookie": token.key + "=" + token.value, "X-CSRF-Token": user["csrf"]}
                self.assertEqual(self.request("/api/stations", headers=authenticated)[0], 200)
                self.assertEqual(self.request("/api/accounts", headers=authenticated)[0], 200 if role == "admin" else 403)
                body = {"device_id": "https-device-" + role, "name": "Synthetic HTTPS device", "kind": "sensor"}
                self.assertEqual(self.request("/api/stations/add-device", body, headers=authenticated)[0], 403 if role == "viewer" else 201)
                self.assertEqual(self.request("/api/stations/add-device", body, headers={**authenticated, "X-CSRF-Token": "wrong"})[0], 403)
                self.assertEqual(self.request("/api/stations", headers={"Origin": origin})[0], 401)
                self.assertEqual(self.request("/api/auth/logout", {}, headers=authenticated)[0], 200)
                self.assertEqual(self.request("/api/stations", headers=authenticated)[0], 401)

    def test_unconfigured_origins_and_forged_forwarding_headers_stay_blocked(self):
        origin = "https://burgwaldhydro.spatialmodeling.org"
        body = {"username": "synthetic-admin", "password": PASSWORD}
        self.assertEqual(self.request("/api/auth/login", body, headers={"Origin": origin})[0], 403)
        self.server.public_origin = access.public_origin(origin)
        for other in ("https://unrelated.example", "https://burgwaldhydro.spatialmodeling.org.evil.example", "http://burgwaldhydro.spatialmodeling.org", "https://burgwaldhydro.spatialmodeling.org:8443", "null"):
            with self.subTest(origin=other):
                self.assertEqual(self.request("/api/auth/login", body, headers={"Origin": other, "X-Forwarded-Host": "burgwaldhydro.spatialmodeling.org", "X-Forwarded-Proto": "https"})[0], 403)
        status, _, headers = self.request("/api/auth/login", body)
        self.assertEqual(status, 200)
        self.assertNotIn("Secure", headers["Set-Cookie"], "Direct local HTTP login must continue to work.")

    def test_public_origin_configuration_is_exact_https_only(self):
        self.assertEqual(access.public_origin("https://EXAMPLE.org:443/"), "https://example.org")
        self.assertEqual(access.public_origin("https://example.org:8443"), "https://example.org:8443")
        for value in ("", "http://example.org", "https://user:password@example.org", "https://example.org/login", "https://example.org?x=1", "https://example.org#fragment", "https://example.org\n"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                access.public_origin(value)


if __name__ == "__main__": unittest.main()
