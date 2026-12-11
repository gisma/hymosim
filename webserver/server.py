"""Serve the Burgwaldhydro workspace and queue approved local test jobs.

Case-dependent requests take ?case=station_<id> (application-selected default); a run's case is read
from its job record.
"""

import argparse
from copy import deepcopy
import fcntl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
import sqlite3
import time
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

from analysis.data_acquisition.precipitation.shared_weather import configured
from spec import cases
from spec.job_protocol import jobs, store, submit
from spec.pilot_recipe import DEFAULTS, LIMITS, resolve
from spec.task_protocol import TASKS, submit_task, tasks
from webserver import access, monitoring, stations, public_models, public_weather
from station_management.accounts import AccessError
from station_management import publication
from webserver.layers import (INFILTRATION, catalog, infiltration_frame, infiltration_layers, infiltration_preview, job_case,
                              layer_root, model_result, read_json, read_point, run_case)

ROOT = Path(__file__).resolve().parent
from hymosim.application import data_root, reference_day, manual_directory

DATA = data_root()
STANDARD_DAY = reference_day()


def standard_day_settings(where):
    day = deepcopy(STANDARD_DAY)
    if day is None:
        return None
    if configured():
        for model in day["models"].values():
            run = model["run"]
            pinned = where.events / run["event_product"]
            if not (pinned / "product.json").is_file():
                revisions = [path for path in pinned.parent.glob(f"{pinned.name}-archive-*/product.json")
                             if re.fullmatch(r"[a-f0-9]{16}", path.parent.name.rsplit("-", 1)[-1])]
                if revisions:
                    current = max(revisions, key=lambda path: (path.stat().st_mtime_ns, path.parent.name))
                    run["event_product"] = current.parent.relative_to(where.events).as_posix()
    return day


class WorkspaceHandler(BaseHTTPRequestHandler):
    def send_body(self, content, kind, status=200, gzip=False, extra_headers=None):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        for key, value in (extra_headers or {}).items():
            self.send_header(key, value)
        if gzip:
            self.send_header("Content-Encoding", "gzip")
        self.end_headers()
        self.wfile.write(content)

    def json(self, value, status=200, extra_headers=None):
        self.send_body(json.dumps(value, allow_nan=False).encode(), "application/json", status, extra_headers=extra_headers)

    def do_GET(self):
        url = urlsplit(self.path)
        route = url.path
        data = self.server.data
        query = parse_qs(url.query)
        if route == "/api/public/stations":
            try:
                result = publication.public_catalog(data) if stations.registry_path(data).is_file() else {"schema_version": 1, "revision": 0, "stations": []}
                self.json(result)
            except (ValueError, OSError, sqlite3.Error):
                self.json({"error": "Public station data are awaiting publication."}, 503)
            return
        if route == "/api/auth/me":
            try:
                self.json(access.require(self, self_service=True))
            except AccessError as error:
                self.json({"error": str(error)}, error.status)
            except (OSError, sqlite3.Error):
                self.json({"error": "Account storage is unavailable."}, 503)
            return
        if route == public_weather.ROUTE or route.startswith(public_weather.ROUTE + "/"):
            public_weather.serve(self, route)
            return
        if route == "/api/public/models" or route.startswith("/api/public/models/"):
            self.public_model_api(data, route, query)
            return
        if route not in access.PUBLIC_ASSETS:
            try:
                access.require(self, admin=route in ("/accounts", "/api/accounts", "/api/accounts/activity", "/settings", "/api/operations/forecast"))
            except AccessError as error:
                if route.startswith(("/api/", "/download/")) or error.status == 503:
                    self.json({"error": str(error)}, error.status)
                else:
                    self.send_body(b"", "text/plain", 303, extra_headers={"Location": "/login?next=" + quote(url.path, safe="")})
                return
            except (OSError, sqlite3.Error):
                self.json({"error": "Account storage is unavailable."}, 503)
                return
        try:
            case_id = cases.check_case(query.get("case", [cases.DEFAULT_CASE])[0])
        except ValueError as error:
            self.json({"error": str(error)}, 400)
            return
        where = cases.paths(data, case_id)
        case = where.case
        if route in ("/help/en.json", "/help/de.json"):
            language = route.split("/")[-1].split(".")[0]
            self.json(json.loads((ROOT / "i18n" / f"app.{language}.json").read_text(encoding="utf-8"))["help"])
            return
        assets = {
            "/settings": (ROOT / "static/settings.html", "text/html; charset=utf-8"),
            "/settings.js": (ROOT / "static/settings.js", "text/javascript; charset=utf-8"),
            "/": (ROOT / "static/workspace.html", "text/html; charset=utf-8"),
            "/help": (ROOT / "static/help.html", "text/html; charset=utf-8"),
            "/help.js": (ROOT / "static/help.js", "text/javascript; charset=utf-8"),
            "/help.css": (ROOT / "static/help.css", "text/css; charset=utf-8"),
            "/login": (ROOT / "static/login.html", "text/html; charset=utf-8"),
            "/login.js": (ROOT / "static/login.js", "text/javascript; charset=utf-8"),
            "/auth-client.js": (ROOT / "static/auth-client.js", "text/javascript; charset=utf-8"),
            "/accounts": (ROOT / "static/accounts.html", "text/html; charset=utf-8"),
            "/accounts.js": (ROOT / "static/accounts.js", "text/javascript; charset=utf-8"),
            "/public": (ROOT / "static/public.html", "text/html; charset=utf-8"),
            "/public.js": (ROOT / "static/public.js", "text/javascript; charset=utf-8"),
            "/models": (ROOT / "static/models.html", "text/html; charset=utf-8"),
            "/weather": (ROOT / "static/weather.html", "text/html; charset=utf-8"),
            "/weather.js": (ROOT / "static/weather.js", "text/javascript; charset=utf-8"),
            "/models.js": (ROOT / "static/models.js", "text/javascript; charset=utf-8"),
            "/model-help.js": (ROOT / "static/model-help.js", "text/javascript; charset=utf-8"),
            "/stations": (ROOT / "static/stations.html", "text/html; charset=utf-8"),
            "/stations.js": (ROOT / "static/stations.js", "text/javascript; charset=utf-8"),
            "/station-i18n.js": (ROOT / "static/station-i18n.js", "text/javascript; charset=utf-8"),
            "/i18n/stations.en.json": (ROOT / "i18n/app.en.json", "application/json; charset=utf-8"),
            "/i18n/stations.de.json": (ROOT / "i18n/app.de.json", "application/json; charset=utf-8"),
            "/i18n/app.en.json": (ROOT / "i18n/app.en.json", "application/json; charset=utf-8"),
            "/i18n/app.de.json": (ROOT / "i18n/app.de.json", "application/json; charset=utf-8"),
            "/stations-map.js": (ROOT / "static/stations-map.js", "text/javascript; charset=utf-8"),
            "/stations.css": (ROOT / "static/stations.css", "text/css; charset=utf-8"),
            "/workspace.js": (ROOT / "static/workspace.js", "text/javascript; charset=utf-8"),
            "/model-display.js": (ROOT / "static/model-display.js", "text/javascript; charset=utf-8"),
            "/model-display.css": (ROOT / "static/model-display.css", "text/css; charset=utf-8"),
            "/workspace-help.js": (ROOT / "static/workspace-help.js", "text/javascript; charset=utf-8"),
            "/help-diagrams.js": (ROOT / "static/help-diagrams.js", "text/javascript; charset=utf-8"),
            "/styles.css": (ROOT / "static/styles.css", "text/css; charset=utf-8"),
            "/terrain.png": (where.web / "terrain.png", "image/png"),
            "/download/intervals": (case / "event/intervals.csv", "text/csv; charset=utf-8"),
            "/download/station-sources": (where.viewer / "station_sources.json", "application/json"),
            "/download/domain-manifest": (where.domain / "domain.json", "application/json"),
            "/download/case-manifest": (case / "case.json", "application/json"),
            "/download/domain": (where.domain / "domain.gpkg", "application/geopackage+sqlite3"),
            "/download/balance": (case / "synthetic_result/water_balance.csv", "text/csv; charset=utf-8"),
        }
        for language in ("en", "de"):
            manual = manual_directory()
            assets[f"/manual/{language}.json"] = (manual / f"manual.{language}.json", "application/json; charset=utf-8")
            assets[f"/manual/{language}.html"] = (manual / f"manual.{language}.html", "text/html; charset=utf-8")
            assets[f"/manual/{language}.pdf"] = (manual / f"burgwaldhydro-manual.{language}.pdf", "application/pdf")
        if route == "/api/application":
            from hymosim.application import load as application_settings
            from hymosim import __version__
            value = application_settings()
            self.json({"framework": "HyMoSim", "version": __version__,
                       "id": value["id"], "title": value["title"],
                       "default_case": value["default_case"]})
            return
        if route == "/api/operations/forecast":
            from webserver import operations
            try:
                self.json(operations.settings(data))
            except (OSError, ValueError) as error:
                self.json({"error": str(error)}, 400)
        elif route == "/api/accounts/activity":
            try:
                with access.store(self) as accounts:
                    self.json(accounts.login_history(username=query.get("username", [None])[0],
                        before=int(query["before"][0]) if "before" in query else None))
            except ValueError as error:
                self.json({"error": str(error)}, 400)
            except (OSError, sqlite3.Error):
                self.json({"error": "Sign-in history is unavailable."}, 503)
        elif route == "/api/accounts":
            with access.store(self) as accounts:
                self.json({"users": accounts.list_users()})
        elif route == "/api/stations":
            try:
                self.json(stations.snapshot(data, demo=getattr(self.server, "station_demo", False)))
            except (ValueError, sqlite3.Error) as error:
                self.json({"error": str(error)}, 409)
            except OSError:
                self.json({"error": "The station registry could not be read."}, 503)
        elif route == "/api/workspace":
            snapshot = where.web / "workspace.json"
            if not snapshot.is_file():
                self.json({"error": "The analysis process has not published the workspace yet."}, 503)
                return
            result = json.loads(snapshot.read_text(encoding="utf-8"))
            summary = case / "synthetic_result/summary.json"
            result["result"] = json.loads(summary.read_text(encoding="utf-8")) if summary.is_file() else None
            self.json(result)
        elif route == "/api/jobs":
            self.json([{**job, "has_layers": (model_result(data, job["id"]) / "water_depth/layer.json").is_file(),
                        "cancel_requested": (data / "jobs" / job["id"] / "cancel.request").is_file()}
                       for job in jobs(data / "jobs") if (job.get("settings") or {}).get("model", "itzi") == "itzi"])
        elif route.startswith("/api/") and self.workspace_api(data, route, query, case_id):
            pass
        elif route == "/api/explorer" or route.startswith("/api/layers/") or route.startswith("/download/run/"):
            self.explorer(data, route, query, case_id)
        elif route in assets and assets[route][0].is_file():
            path, kind = assets[route]
            self.send_body(path.read_bytes(), kind)
        else:
            self.json({"error": "Not found"}, 404)

    def public_model_api(self, data, route, query):
        try:
            if route == "/api/public/models":
                self.json(public_models.listing(data))
                return
            match = re.fullmatch(r"/api/public/models/([a-f0-9]{32})(?:/(.*))?", route)
            if not match:
                raise ValueError("Unknown public result.")
            identifier, action = match.groups()
            if action is None:
                self.json(public_models.detail(data, identifier))
            elif action == "outlet":
                self.json(public_models.outlet(data, identifier))
            elif action == "point":
                self.json(public_models.point(data, identifier, int(query["row"][0]), int(query["column"][0])))
            elif action == "download/summary":
                self.send_body(json.dumps(public_models.record(data, identifier)).encode(), "application/json",
                               extra_headers={"Content-Disposition": f'attachment; filename="itzi-{identifier}-summary.json"'})
            elif action == "download/outlet":
                self.send_body(public_models.outlet_csv(data, identifier), "text/csv; charset=utf-8",
                               extra_headers={"Content-Disposition": f'attachment; filename="itzi-{identifier}-outlet.csv"'})
            elif re.fullmatch(r"frame/[a-z][a-z0-9_]*/\d+", action):
                _, layer, index = action.split("/")
                self.send_body(public_models.frame(data, identifier, layer, int(index)),
                               "application/octet-stream", gzip=True)
            else:
                raise ValueError("Unknown public result.")
        except (ValueError, KeyError, TypeError, OSError):
            self.json({"error": "This public result is unavailable."}, 404)

    def workspace_api(self, data, route, query, case):
        """Monitoring, pipeline, task and run-analysis endpoints. Returns False if not handled."""
        try:
            if route == "/api/catchments":
                self.json(cases.register(data))
            elif route == "/api/network":
                self.json(monitoring.network(data))
            elif route == "/api/devices":
                self.json(monitoring.devices(data))
            elif route.startswith("/api/device/"):
                self.json(monitoring.device_series(data, route.rsplit("/", 1)[-1],
                                                   query.get("variable", ["distance"])[0]))
            elif route.startswith("/api/stage/"):
                self.json(monitoring.stage_series(data, route.rsplit("/", 1)[-1]))
            elif route == "/api/pipeline":
                tasks_info = [{"task": key, "title": "Check the shared weather archive"
                               if key == "sync_icon_archive" and configured() else task["title"]}
                              for key, task in TASKS.items()]
                self.json({"products": monitoring.pipeline(data), "tasks": tasks_info})
            elif route == "/api/tasks":
                self.json(tasks(data / "tasks"))
            elif route == "/api/events":
                self.json({"products": monitoring.events(data, case), "case": case, "shared_weather": configured(),
                           "standard_day": standard_day_settings(cases.paths(data, case))})
            elif route == "/api/infiltration" or route.startswith("/api/infiltration/"):
                key = route.removeprefix("/api/infiltration/") if route != "/api/infiltration" else None
                product = query.get("product", [None])[0]
                if key and (key not in INFILTRATION or product is None):
                    raise ValueError("Unknown infiltration parameter frame.")
                root, info = infiltration_preview(data, case, product, exact=key is not None)
                if key:
                    if not info or key not in info["layers"]:
                        raise FileNotFoundError("Infiltration parameters are not prepared.")
                    self.send_body(infiltration_frame(data, root, key, info["grid"]),
                                   "application/octet-stream", gzip=True)
                else:
                    self.json({"infiltration": info})
            elif route.startswith("/api/event/"):
                parts = route[len("/api/event/"):].split("/")
                identifier = "/".join(parts[:2])
                detail = monitoring.event_detail(data, identifier, case)
                if len(parts) == 4 and parts[2] == "frame":
                    if not 0 <= int(parts[3]) < len(detail["frames"]["times"]):
                        raise ValueError("Invalid time step")
                    self.send_body(monitoring.event_frame(data, identifier, parts[3], case),
                                   "application/octet-stream", gzip=True)
                else:
                    self.json(detail)
            elif re.fullmatch(r"/api/runs/[a-f0-9]{32}/maxdepth", route):
                self.send_body(monitoring.run_max_depth(data, route.split("/")[3]), "application/octet-stream", gzip=True)
            elif route == "/api/grid":
                self.json(json.loads((cases.paths(data, case).viewer / "grid.json").read_text(encoding="utf-8")))
            elif re.fullmatch(r"/api/runs/[a-f0-9]{32}/point", route):
                self.json(monitoring.run_point(data, route.split("/")[3], int(query["row"][0]), int(query["column"][0])))
            elif re.fullmatch(r"/api/runs/[a-f0-9]{32}/outlet", route):
                self.json(monitoring.outlet_series(data, route.split("/")[3]))
            else:
                return False
        except FileNotFoundError:
            self.json({"error": "Not available yet."}, 404)
        except (ValueError, KeyError) as error:
            self.json({"error": str(error)}, 400)
        return True

    def standard_day(self, action, model=None, case=cases.DEFAULT_CASE):
        """Prepare the standard-day products of a catchment, or queue the standard run of one model."""
        data = self.server.data
        where = cases.runnable(data, cases.check_case(case))
        day = standard_day_settings(where)
        if day is None:
            raise ValueError("The selected application has no reference event recipe.")
        if action == "prepare":
            return [submit_task(data / "tasks", {"task": "build_event", "params": {
                "start": day["event"]["start"], "end": day["event"]["end"], "source": p["source"],
                "method": p["method"], "parameters": p["parameters"], "fetch": False, "case": case}})
                for p in day["products"]]
        if action == "run":
            if model not in day["models"]:
                raise ValueError("Choose the model for the standard run")
            run = day["models"][model]["run"]
            if not (where.events / run["event_product"] / "product.json").is_file():
                raise ValueError("Prepare the standard day first (its rainfall product is missing).")
            return [submit(data / "jobs", {"case": case, "scenario": "synthetic",
                                           "settings": {"model": model, "source": "event", **run}})]
        raise ValueError("action must be prepare or run")

    def explorer(self, data, route, query, case):
        run = query.get("run", ["reference"])[0]
        try:
            case = run_case(data, run, case)
            if route == "/api/explorer":
                result = catalog(data, run, case)
                result.update(defaults=DEFAULTS, limits=LIMITS, case=case)
                base = model_result(data, run, case)
                summary = base / "summary.json"
                result["summary"] = read_json(summary) if summary.is_file() else None
                for key, path in (
                    ("rainfall_checks", cases.paths(data, case).viewer / "rainfall_checks.json"),
                    ("run_check", base / "rainfall_check.json"),
                ):
                    result[key] = read_json(path) if path.is_file() else None
                self.json(result)
            elif route.startswith("/download/run/"):
                name = route.rsplit("/", 1)[-1]
                files = {"balance": ("water_balance.csv", "text/csv"), "netcdf": ("results.nc", "application/x-netcdf"),
                         "maximum-depth": ("maximum_water_depth_m.tif", "image/tiff"),
                         "settings": ("summary.json", "application/json")}
                if name not in files:
                    raise ValueError("Unknown download")
                filename, kind = files[name]
                self.send_body((model_result(data, run, case) / filename).read_bytes(), kind)
            else:
                _, _, _, layer, action = route.split("/")
                if layer in INFILTRATION:
                    if action != "0" or not re.fullmatch(r"[a-f0-9]{32}", run):
                        raise ValueError("Select an infiltration layer for a model run.")
                    grid = read_json(cases.paths(data, case).viewer / "grid.json")
                    status = read_json(data / "jobs" / run / "status.json")
                    root, info = infiltration_layers(data, run, case, status.get("settings") or {}, grid)
                    if not info or layer not in info["layers"]:
                        raise FileNotFoundError(layer)
                    self.send_body(infiltration_frame(data, root, layer, grid), "application/octet-stream", gzip=True)
                    return
                root = layer_root(data, run, layer, case)
                if action == "point":
                    grid = read_json(cases.paths(data, case).viewer / "grid.json")
                    self.json(read_point(root, grid, int(query["row"][0]), int(query["column"][0])))
                else:
                    count = len(read_json(root / "layer.json")["times"])
                    index = int(action)
                    if not 0 <= index < count:
                        raise ValueError("Invalid time step")
                    self.send_body((root / f"{index:03d}.f32.gz").read_bytes(),
                                   "application/octet-stream", gzip=True)
        except (ValueError, KeyError) as error:
            self.json({"error": str(error)}, 400)
        except FileNotFoundError:
            self.json({"error": "This layer or run is unavailable."}, 404)

    def do_POST(self):
        route = urlsplit(self.path).path
        cancel = re.fullmatch(r"/api/jobs/([a-f0-9]{32})/(cancel|delete)", route)
        if route not in ("/api/jobs", "/api/recipe/check", "/api/tasks", "/api/standard-day",
                         "/api/catchments/release", "/api/operations/forecast") and route not in stations.WRITE_ROUTES | access.AUTH_ROUTES | access.ACCOUNT_ROUTES and not cancel:
            self.json({"error": "Not found"}, 404)
            return
        try:
            access.check_origin(self)
        except AccessError as error:
            self.json({"error": str(error)}, error.status)
            return
        user = None
        if route != "/api/auth/login":
            try:
                user = access.require(self, write=True,
                    admin=route in access.ACCOUNT_ROUTES or route in ("/api/stations/publication", "/api/catchments/release", "/api/operations/forecast"),
                    self_service=route in access.AUTH_ROUTES)
            except AccessError as error:
                self.json({"error": str(error)}, error.status)
                return
            except (OSError, sqlite3.Error):
                self.json({"error": "Account storage is unavailable."}, 503)
                return
        if cancel:
            folder = self.server.data / "jobs" / cancel[1]
            try:
                record = read_json(folder / "status.json")
            except FileNotFoundError:
                self.json({"error": "Unknown job"}, 404)
                return
            if cancel[2] == "delete":
                # The worker holds this lock from the queued-to-running transition through execution.
                with (folder / "worker.lock").open("a") as lock:
                    deadline = time.monotonic() + 8
                    while True:
                        try:
                            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                            break
                        except BlockingIOError:
                            if time.monotonic() >= deadline:
                                self.json({"error": "The worker is still processing this run; retry after it stops"}, 409)
                                return
                            time.sleep(.1)
                    record = read_json(folder / "status.json")
                    if record["status"] == "running":
                        self.json({"error": "The run is active; wait until it has stopped"}, 409)
                        return
                    if record["status"] == "queued":
                        record["status"] = "cancelled"
                        from spec.job_protocol import now
                        record["updated_at"] = now()
                        store(folder / "status.json", record)
                    trash = self.server.data / "trash/jobs"
                    trash.mkdir(parents=True, exist_ok=True)
                    destination = trash / cancel[1]
                    if destination.exists():
                        self.json({"error": "A trashed run with this identifier already exists"}, 409)
                        return
                    folder.rename(destination)
                self.json({"status": "moved to trash", "path": f"trash/jobs/{cancel[1]}"}, 200)
                return
            if record["status"] not in ("queued", "running"):
                self.json({"error": "Only queued or running jobs can be stopped"}, 409)
                return
            (folder / "cancel.request").touch()
            self.json({"status": "stop requested"}, 202)
            return
        if self.headers.get_content_type() != "application/json":
            self.json({"error": "Expected a JSON request."}, 415)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 4096:
                raise ValueError("Invalid request length")
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError("Send a JSON object.")
            if route in access.AUTH_ROUTES:
                with access.store(self) as accounts:
                    if route == "/api/auth/login":
                        token, result = accounts.login(body.get("username"), body.get("password"), peer=self.client_address[0])
                        header = access.cookie_header(token, secure=access.secure_cookie(self))
                    elif route == "/api/auth/logout":
                        accounts.logout(access.cookie_token(self))
                        result, header = {"signed_out": True}, access.cookie_header("", clear=True, secure=access.secure_cookie(self))
                    else:
                        accounts.change_password(user["username"], body.get("current_password"), body.get("new_password"))
                        if user["username"] == "admin" and user["must_change"]:
                            (accounts.path.parent / "initial-admin-password.txt").unlink(missing_ok=True)
                        token, result = accounts.login(user["username"], body.get("new_password"), peer=self.client_address[0], event="password_change")
                        header = access.cookie_header(token, secure=access.secure_cookie(self))
                self.json(result, extra_headers={"Set-Cookie": header})
            elif route == "/api/operations/forecast":
                from webserver import operations
                self.json(operations.update(self.server.data, body))
            elif route in access.ACCOUNT_ROUTES:
                with access.store(self) as accounts:
                    operation = {"/api/accounts/add": accounts.add_user, "/api/accounts/update": accounts.update_user,
                                 "/api/accounts/delete": accounts.delete_user}[route]
                    self.json(operation(**body), 201)
            elif route in stations.WRITE_ROUTES:
                self.json(stations.apply(self.server.data, route, body), 201)
            elif route == "/api/standard-day":
                self.json(self.standard_day(body.get("action"), body.get("model"),
                                            body.get("case", cases.DEFAULT_CASE)), 202)
            elif route == "/api/catchments/release":
                self.json(cases.release(self.server.data, str(body.get("station", "")), body.get("reason")), 201)
            elif route == "/api/recipe/check":
                result = resolve(body.get("settings"), self.server.data,
                                 cases.check_case(body.get("case", cases.DEFAULT_CASE)))
                result["notes_messages"] = []
                for index, note in enumerate(result["notes"]):
                    if index == 0 and result["settings"]["source"] != "synthetic" and result["settings"].get("infiltration_method") != "green_ampt":
                        result["notes_messages"].append({
                            "key": "Constant infiltration capacity {rate} mm/h on every cell: rain above this rate becomes surface water, rain below it is removed without a soil-storage limit. Exploratory only; no saturation excess or subsurface flow.",
                            "values": {"rate": result["settings"]["infiltration"]}})
                    else:
                        result["notes_messages"].append({"key": note, "values": {}})
                self.json(result)
            elif route == "/api/tasks":
                if body.get("task") == "catchment_batch":
                    from webserver import operations
                    self.json(operations.queue_batch(self.server.data, body), 202)
                else:
                    self.json(submit_task(self.server.data / "tasks", body), 202)
            else:
                self.json(submit(self.server.data / "jobs", body), 202)
        except AccessError as error:
            self.json({"error": str(error)}, error.status)
        except (ValueError, FileNotFoundError) as error:
            self.json({"error": str(error)}, 400)
        except TypeError:
            self.json({"error": "Missing or unexpected request fields."}, 400)
        except sqlite3.IntegrityError:
            self.json({"error": "This ID already exists or a referenced station, site or device is missing."}, 409)
        except sqlite3.Error:
            self.json({"error": "The station registry is unavailable or busy."}, 409)
        except OSError:
            self.json({"error": "The request could not be saved in the selected data directory."}, 503)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--public-origin", default=os.environ.get("BURGWALDHYDRO_PUBLIC_ORIGIN"),
                        help="Allow this exact HTTPS origin through a reverse proxy; no wildcard hosts")
    args = parser.parse_args()
    from station_management.storage import workspace_lock
    with workspace_lock(args.data):
        serve(args, parser)


def serve(args, parser):
    from station_management.storage import prepare_inventory
    from station_management.accounts import provision
    private = prepare_inventory(args.data)
    origin = args.public_origin
    origin_file = private / "public-origin.txt"
    if origin is None and origin_file.is_file():
        origin = origin_file.read_text(encoding="utf-8").strip()
    try:
        origin = access.public_origin(origin)
    except ValueError as error:
        parser.error(str(error))
    password_file = provision(args.data, private)
    if password_file:
        print(f"Initial admin password file (owner only): {password_file}", flush=True)
    publication.export(args.data)
    with ThreadingHTTPServer(("127.0.0.1", args.port), WorkspaceHandler) as server:
        server.data = args.data.resolve()
        server.public_origin = origin
        print(f"http://127.0.0.1:{server.server_port}/", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
