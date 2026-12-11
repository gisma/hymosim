"""Local inventory, independent of collectors, model software and vendor services.

Ecowitt's field survey informed deployment identity and half-open validity checks.
See README.md for source provenance and the different Burgwald data model.
"""

from __future__ import annotations

from datetime import date, datetime, time, timezone
import math
import json
import os
from pathlib import Path
import re
import sqlite3
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


REPOSITORY = Path(__file__).resolve().parents[1]
SCHEMA_VERSION = 4
APPLICATION_ID = 0x42574853
DEVICE_KINDS = ("sensor", "logger", "radio_node", "gateway", "other")
CONDITIONS = ("unknown", "serviceable", "needs_check", "faulty", "retired")
SITE_KINDS = ("measurement", "storage", "infrastructure", "other")
DEVICE_RECORD_STATES = ("unverified", "confirmed")
SITE_RECORD_STATES = ("planned", "unverified", "confirmed")
TABLE_IDS = {"stations": "station_id", "sites": "site_id", "devices": "device_id",
             "deployments": "deployment_id", "streams": "stream_id", "assignments": "assignment_id",
             "source_records": "record_id"}
TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})")

SCHEMA = """
CREATE TABLE stations (
    station_id TEXT PRIMARY KEY NOT NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL
);
CREATE TABLE sites (
    site_id TEXT PRIMARY KEY NOT NULL,
    station_id TEXT REFERENCES stations(station_id),
    name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('measurement', 'storage', 'infrastructure', 'other')),
    longitude REAL,
    latitude REAL,
    position_method TEXT NOT NULL,
    accuracy_m REAL CHECK(accuracy_m >= 0),
    description TEXT NOT NULL,
    record_status TEXT NOT NULL DEFAULT 'unverified' CHECK(record_status IN ('planned', 'unverified', 'confirmed')),
    source TEXT NOT NULL DEFAULT '',
    CHECK((longitude IS NULL AND latitude IS NULL) OR
          (longitude IS NOT NULL AND latitude IS NOT NULL AND
           longitude BETWEEN -180 AND 180 AND latitude BETWEEN -90 AND 90))
);
CREATE TABLE devices (
    device_id TEXT PRIMARY KEY NOT NULL,
    name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('sensor', 'logger', 'radio_node', 'gateway', 'other')),
    manufacturer TEXT NOT NULL,
    model TEXT NOT NULL,
    serial_number TEXT NOT NULL,
    custodian TEXT NOT NULL,
    condition TEXT NOT NULL CHECK(condition IN
        ('unknown', 'serviceable', 'needs_check', 'faulty', 'retired')),
    notes TEXT NOT NULL,
    record_status TEXT NOT NULL DEFAULT 'unverified' CHECK(record_status IN ('unverified', 'confirmed')),
    source TEXT NOT NULL DEFAULT ''
);
CREATE TABLE deployments (
    deployment_id TEXT PRIMARY KEY NOT NULL,
    device_id TEXT NOT NULL REFERENCES devices(device_id),
    site_id TEXT NOT NULL REFERENCES sites(site_id),
    started_at TEXT NOT NULL,
    start_precision TEXT NOT NULL CHECK(start_precision IN ('day', 'instant')),
    start_utc TEXT NOT NULL,
    ended_at TEXT,
    end_precision TEXT CHECK(end_precision IN ('day', 'instant')),
    end_utc TEXT,
    end_recorded_by TEXT,
    end_source TEXT,
    date_timezone TEXT NOT NULL,
    recorded_by TEXT NOT NULL,
    source TEXT NOT NULL,
    notes TEXT NOT NULL,
    CHECK(end_utc IS NULL OR end_utc > start_utc)
);
CREATE INDEX deployments_by_device ON deployments(device_id, start_utc, end_utc);
"""

IMPORT_SCHEMA = """CREATE TABLE import_records (
    dataset_id TEXT NOT NULL, record_key TEXT NOT NULL, table_name TEXT NOT NULL,
    record_id TEXT NOT NULL, source TEXT NOT NULL, imported_at_utc TEXT NOT NULL,
    PRIMARY KEY (dataset_id, record_key, table_name)
)"""

PUBLIC_SCHEMA = """
CREATE TABLE public_sites (
    site_id TEXT PRIMARY KEY NOT NULL REFERENCES sites(site_id),
    public_id TEXT NOT NULL UNIQUE, label TEXT NOT NULL,
    enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
    release_coordinates INTEGER NOT NULL CHECK(release_coordinates IN (0,1))
);
CREATE TABLE publication_state (id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL);
INSERT INTO publication_state VALUES (1,0);
"""

NETWORK_SCHEMA = """
ALTER TABLE sites ADD COLUMN watercourse TEXT NOT NULL DEFAULT '';
ALTER TABLE sites ADD COLUMN drainage_group TEXT NOT NULL DEFAULT '';
ALTER TABLE sites ADD COLUMN sensor_families TEXT NOT NULL DEFAULT '[]';
ALTER TABLE sites ADD COLUMN model_reference INTEGER NOT NULL DEFAULT 0 CHECK(model_reference IN (0,1));
CREATE UNIQUE INDEX one_model_reference ON sites(station_id) WHERE model_reference=1 AND station_id IS NOT NULL;
CREATE TABLE streams (
    stream_id TEXT PRIMARY KEY NOT NULL,
    device_id TEXT NOT NULL REFERENCES devices(device_id),
    collector TEXT NOT NULL, source_device_id TEXT NOT NULL,
    sensor_family TEXT NOT NULL, source TEXT NOT NULL,
    UNIQUE(collector, source_device_id)
);
CREATE TABLE assignments (
    assignment_id TEXT PRIMARY KEY NOT NULL,
    site_id TEXT NOT NULL REFERENCES sites(site_id),
    stream_id TEXT REFERENCES streams(stream_id),
    deployment_id TEXT REFERENCES deployments(deployment_id),
    sensor_family TEXT NOT NULL,
    reference_height_m REAL, sensor_offset_m REAL,
    baro_corrected TEXT NOT NULL CHECK(baro_corrected IN ('yes','no','unknown')),
    valid_from_utc TEXT NOT NULL, valid_to_utc TEXT NOT NULL,
    source TEXT NOT NULL, note TEXT NOT NULL,
    record_status TEXT NOT NULL CHECK(record_status IN ('unverified','confirmed'))
);
CREATE TABLE source_records (
    record_id TEXT PRIMARY KEY NOT NULL, dataset_id TEXT NOT NULL,
    record_key TEXT NOT NULL, source TEXT NOT NULL, payload_json TEXT NOT NULL,
    UNIQUE(dataset_id, record_key)
);
"""


def default_database() -> Path:
    """Use Burgwald's external data root without importing analysis code."""
    root = Path(os.environ.get("BURGWALDHYDRO_DATA", REPOSITORY.parent / "burgwaldhydro-data"))
    from .storage import private_path
    return private_path(root, "stations.sqlite3")


def database_path(path: str | Path) -> Path:
    path = Path(path).expanduser().resolve()
    if path.is_relative_to(REPOSITORY):
        raise ValueError("Keep the station database outside the code repository.")
    return path


def text(value: str, field: str, *, required: bool = False) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be text.")
    value = value.strip()
    if required and not value:
        raise ValueError(f"{field} is required.")
    return value


def choice(value: str, field: str, options: tuple[str, ...]) -> str:
    if value not in options:
        raise ValueError(f"{field} must be one of: {', '.join(options)}.")
    return value


def number(value: float | None, field: str, low: float, high: float) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a finite number.")
    if not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"{field} must be finite and between {low} and {high}.")
    return value


def time_value(value: str, date_timezone: str) -> tuple[str, str, str]:
    """Keep calendar-day precision; use local midnight only for inventory checks."""
    value = text(value, "time", required=True)
    date_timezone = text(date_timezone, "date_timezone", required=True)
    try:
        zone = ZoneInfo(date_timezone)
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            day = date.fromisoformat(value)
            instant = datetime.combine(day, time(), tzinfo=zone)
            stored, precision = day.isoformat(), "day"
        else:
            # Require the extended form with an explicit UTC offset.
            if not TIMESTAMP.fullmatch(value):
                raise ValueError()
            if not value.endswith("Z") and (int(value[-5:-3]) > 23 or int(value[-2:]) > 59):
                raise ValueError()
            instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if instant.tzinfo is None or instant.utcoffset() is None:
                raise ValueError()
            stored, precision = "", "instant"
        utc = instant.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
    except (ValueError, OverflowError, ZoneInfoNotFoundError) as error:
        raise ValueError("Use YYYY-MM-DD or an ISO timestamp with UTC offset, and a valid date timezone.") from error
    return stored if precision == "day" else utc, precision, utc


class Registry:
    """An explicitly initialised, versioned SQLite inventory."""

    def __init__(self, path: str | Path):
        self.path = database_path(path)
        if not self.path.is_file():
            raise ValueError("Station database does not exist; run init first.")
        self.connection = sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True)
        try:
            self.connection.row_factory = sqlite3.Row
            self.connection.execute("PRAGMA foreign_keys = ON")
            version = self.connection.execute("PRAGMA user_version").fetchone()[0]
            application = self.connection.execute("PRAGMA application_id").fetchone()[0]
            if (version, application) != (SCHEMA_VERSION, APPLICATION_ID):
                raise ValueError("Unsupported station database; use migrate for older versions. No changes were made.")
        except Exception:
            self.connection.close()
            raise

    @classmethod
    def initialise(cls, path: str | Path) -> bool:
        """Create a private database once; preserve existing databases."""
        path = database_path(path)
        if path.exists():
            with cls(path):
                return False
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(descriptor)
        connection = sqlite3.connect(path)
        try:
            connection.executescript(
                f"BEGIN;\n{SCHEMA}\n{IMPORT_SCHEMA};\n{PUBLIC_SCHEMA}\n{NETWORK_SCHEMA}\nPRAGMA user_version = {SCHEMA_VERSION};\n"
                f"PRAGMA application_id = {APPLICATION_ID};\nCOMMIT;"
            )
        except Exception:
            connection.close()
            path.unlink()
            raise
        finally:
            connection.close()
        return True

    @classmethod
    def migrate(cls, path: str | Path) -> bool:
        path = database_path(path)
        if not path.is_file():
            raise ValueError("Station database does not exist; run init first.")
        connection = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)
        try:
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                application = connection.execute("PRAGMA application_id").fetchone()[0]
                version = connection.execute("PRAGMA user_version").fetchone()[0]
                if application != APPLICATION_ID or version not in (1, 2, 3, SCHEMA_VERSION):
                    raise ValueError("Unsupported station database; no changes were made.")
                if version == SCHEMA_VERSION:
                    return False
                if version == 1:
                    for table, options in (("sites", "'planned', 'unverified', 'confirmed'"),
                                           ("devices", "'unverified', 'confirmed'")):
                        connection.execute(f"ALTER TABLE {table} ADD COLUMN record_status TEXT NOT NULL DEFAULT 'unverified' CHECK(record_status IN ({options}))")
                        connection.execute(f"ALTER TABLE {table} ADD COLUMN source TEXT NOT NULL DEFAULT ''")
                    connection.execute(IMPORT_SCHEMA)
                scripts = (PUBLIC_SCHEMA if version < 3 else "") + NETWORK_SCHEMA
                for statement in scripts.split(";"):
                    if statement.strip():
                        connection.execute(statement)
                connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            return True
        finally:
            connection.close()

    def __enter__(self) -> Registry:
        return self

    def __exit__(self, *_):
        self.connection.close()

    def get(self, table: str, identifier: str) -> dict:
        key = self._table_id(table)
        row = self.connection.execute(f"SELECT * FROM {table} WHERE {key} = ?", (identifier,)).fetchone()
        if row is None:
            raise ValueError(f"Unknown {key}: {identifier}")
        return self._decode(table, row)

    @staticmethod
    def _decode(table, row):
        result = dict(row)
        if table == "sites":
            result["sensor_families"] = json.loads(result["sensor_families"])
            result["model_reference"] = bool(result["model_reference"])
        return result

    @staticmethod
    def _table_id(table: str) -> str:
        if table not in TABLE_IDS:
            raise ValueError("Unknown registry table.")
        return TABLE_IDS[table]

    def list(self, table: str) -> list[dict]:
        key = self._table_id(table)
        return [self._decode(table, row) for row in self.connection.execute(f"SELECT * FROM {table} ORDER BY {key}")]

    def _insert(self, table: str, row: dict) -> dict:
        key = self._table_id(table)
        fields = ", ".join(row)
        placeholders = ", ".join("?" for _ in row)
        if self.connection.in_transaction:
            self.connection.execute(f"INSERT INTO {table} ({fields}) VALUES ({placeholders})", tuple(row.values()))
        else:
            with self.connection:
                self.connection.execute(f"INSERT INTO {table} ({fields}) VALUES ({placeholders})", tuple(row.values()))
        return self.get(table, row[key])

    def add_station(self, station_id: str, name: str, *, description: str = "") -> dict:
        return self._insert("stations", {
            "station_id": text(station_id, "station_id", required=True),
            "name": text(name, "name", required=True),
            "description": text(description, "description"),
        })

    def add_site(self, site_id: str, name: str, **properties) -> dict:
        return self._insert("sites", self._site_row(site_id, name, **properties))

    @staticmethod
    def _site_row(site_id: str, name: str, *, station_id: str | None = None,
                 kind: str = "measurement", longitude: float | None = None,
                 latitude: float | None = None, position_method: str = "",
                 accuracy_m: float | None = None, description: str = "",
                 record_status: str = "unverified", source: str = "", watercourse: str = "",
                 drainage_group: str = "", sensor_families=None, model_reference: bool = False) -> dict:
        longitude = number(longitude, "longitude", -180, 180)
        latitude = number(latitude, "latitude", -90, 90)
        accuracy_m = number(accuracy_m, "accuracy_m", 0, float("inf"))
        position_method = text(position_method, "position_method")
        if (longitude is None) != (latitude is None):
            raise ValueError("Supply both longitude and latitude, or leave both unknown.")
        if longitude is not None and not position_method:
            raise ValueError("Known coordinates require a position_method.")
        if longitude is None and accuracy_m is not None:
            raise ValueError("Position accuracy requires coordinates.")
        record_status = choice(record_status, "record_status", SITE_RECORD_STATES)
        source = text(source, "source", required=record_status == "confirmed")
        if sensor_families is None:
            sensor_families = []
        if not isinstance(sensor_families, list) or not all(isinstance(v, str) and v.strip() for v in sensor_families):
            raise ValueError("Sensor families must be a list of non-empty names.")
        if not isinstance(model_reference, bool):
            raise ValueError("Model reference must be true or false.")
        if model_reference and kind != "measurement":
            raise ValueError("Only measurement sites can be selected as model references.")
        return {
            "site_id": text(site_id, "site_id", required=True),
            "station_id": text(station_id, "station_id", required=True) if station_id is not None else None,
            "name": text(name, "name", required=True), "kind": choice(kind, "kind", SITE_KINDS),
            "longitude": longitude, "latitude": latitude, "position_method": position_method,
            "accuracy_m": accuracy_m, "description": text(description, "description"),
            "record_status": record_status, "source": source,
            "watercourse": text(watercourse, "watercourse"), "drainage_group": text(drainage_group, "drainage_group"),
            "sensor_families": json.dumps(sorted(set(v.strip() for v in sensor_families))),
            "model_reference": int(model_reference),
        }

    def update_site(self, site_id: str, **changes) -> dict:
        previous = self.get("sites", site_id)
        if not changes or changes.keys() - (previous.keys() - {"site_id"}):
            raise ValueError("Supply site fields to update; the site identity is fixed.")
        row = self._site_row(**{**previous, **changes})
        with self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            if previous["longitude"] is not None and (previous["longitude"], previous["latitude"]) != (row["longitude"], row["latitude"]):
                if self.connection.execute("SELECT 1 FROM deployments WHERE site_id = ? LIMIT 1", (site_id,)).fetchone():
                    raise ValueError("This site has deployment history. Record a relocation as a new site; historical position corrections need a separate review.")
            fields = {key: value for key, value in row.items() if key != "site_id"}
            self.connection.execute("UPDATE sites SET " + ", ".join(f"{key} = ?" for key in fields) + " WHERE site_id = ?", (*fields.values(), site_id))
            self.connection.execute("UPDATE publication_state SET revision=revision+1 WHERE id=1")
        return self.get("sites", site_id)

    def add_device(self, device_id: str, name: str, *, kind: str,
                   manufacturer: str = "", model: str = "", serial_number: str = "",
                   custodian: str = "", condition: str = "unknown", notes: str = "",
                   record_status: str = "unverified", source: str = "") -> dict:
        row = {field: text(value, field) for field, value in {
            "manufacturer": manufacturer, "model": model, "serial_number": serial_number,
            "custodian": custodian, "notes": notes,
        }.items()}
        row.update(device_id=text(device_id, "device_id", required=True),
                   name=text(name, "name", required=True), kind=choice(kind, "kind", DEVICE_KINDS),
                   condition=choice(condition, "condition", CONDITIONS))
        row["record_status"] = choice(record_status, "record_status", DEVICE_RECORD_STATES)
        row["source"] = text(source, "source", required=record_status == "confirmed")
        return self._insert("devices", row)

    def update_device(self, device_id: str, **changes) -> dict:
        allowed = {"name", "manufacturer", "model", "serial_number", "custodian", "condition", "notes", "record_status", "source"}
        if not changes or changes.keys() - allowed:
            raise ValueError("Supply device fields to update; identity and kind are fixed.")
        row = {field: choice(value, field, CONDITIONS) if field == "condition"
               else choice(value, field, DEVICE_RECORD_STATES) if field == "record_status"
               else text(value, field, required=field == "name") for field, value in changes.items()}
        merged = {**self.get("devices", device_id), **row}
        if merged["record_status"] == "confirmed" and not merged["source"]:
            raise ValueError("Confirmed hardware needs a source reference.")
        with self.connection:
            self.connection.execute(
                "UPDATE devices SET " + ", ".join(f"{field} = ?" for field in row) + " WHERE device_id = ?",
                (*row.values(), device_id),
            )
        return self.get("devices", device_id)

    def deploy(self, deployment_id: str, device_id: str, site_id: str, started_at: str, *,
               recorded_by: str, ended_at: str | None = None, date_timezone: str = "Europe/Berlin",
               source: str = "", notes: str = "") -> dict:
        date_timezone = text(date_timezone, "date_timezone", required=True)
        recorded_by = text(recorded_by, "recorded_by", required=True)
        source = text(source, "source")
        start, start_precision, start_utc = time_value(started_at, date_timezone)
        end, end_precision, end_utc = time_value(ended_at, date_timezone) if ended_at is not None else (None, None, None)
        if end_utc is not None and end_utc <= start_utc:
            raise ValueError("Deployment end must be after its start.")
        row = {"deployment_id": text(deployment_id, "deployment_id", required=True),
               "device_id": text(device_id, "device_id", required=True),
               "site_id": text(site_id, "site_id", required=True),
               "started_at": start, "start_precision": start_precision, "start_utc": start_utc,
               "ended_at": end, "end_precision": end_precision, "end_utc": end_utc,
               "end_recorded_by": recorded_by if end is not None else None,
               "end_source": source if end is not None else None,
               "date_timezone": date_timezone, "recorded_by": recorded_by,
               "source": source, "notes": text(notes, "notes")}
        # Acquire the writer lock before checking: two operators cannot install the
        # same physical device concurrently after both seeing an empty interval.
        with self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            site = self.connection.execute("SELECT record_status FROM sites WHERE site_id = ?", (row["site_id"],)).fetchone()
            if site and site[0] == "planned":
                raise ValueError("Confirm or review the actual site before installing hardware at a planned location.")
            conflict = self.connection.execute(
                "SELECT deployment_id FROM deployments WHERE device_id = ? "
                "AND (end_utc IS NULL OR end_utc > ?) AND (? IS NULL OR start_utc < ?)",
                (row["device_id"], start_utc, end_utc, end_utc),
            ).fetchone()
            if conflict:
                raise ValueError(f"Device already has an overlapping deployment: {conflict[0]}")
            fields = ", ".join(row)
            self.connection.execute(
                f"INSERT INTO deployments ({fields}) VALUES ({', '.join('?' for _ in row)})", tuple(row.values())
            )
        return self.get("deployments", row["deployment_id"])

    def close_deployment(self, deployment_id: str, ended_at: str, *, recorded_by: str, source: str = "") -> dict:
        recorded_by = text(recorded_by, "recorded_by", required=True)
        source = text(source, "source")
        with self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            row = self.get("deployments", deployment_id)
            if row["ended_at"] is not None:
                raise ValueError("Deployment is already closed; its historical interval is preserved.")
            end, precision, end_utc = time_value(ended_at, row["date_timezone"])
            if end_utc <= row["start_utc"]:
                raise ValueError("Deployment end must be after its start.")
            self.connection.execute(
                "UPDATE deployments SET ended_at = ?, end_precision = ?, end_utc = ?, "
                "end_recorded_by = ?, end_source = ? WHERE deployment_id = ?",
                (end, precision, end_utc, recorded_by, source, deployment_id),
            )
        return self.get("deployments", deployment_id)

    def add_stream(self, stream_id, device_id, collector, source_device_id, sensor_family, source):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", source_device_id):
            raise ValueError("Source device identifier must be a safe file identifier.")
        return self._insert("streams", {key: text(value, key, required=True) for key, value in {
            "stream_id": stream_id, "device_id": device_id, "collector": collector,
            "source_device_id": source_device_id, "sensor_family": sensor_family, "source": source}.items()})

    def assignment_issues(self, row):
        """Recheck against current inventory; later edits cannot leave an obsolete binding active."""
        issues = []
        if row["record_status"] != "confirmed":
            issues.append("unverified_assignment")
        if not row["stream_id"]:
            issues.append("no_device")
            return issues
        stream = self.get("streams", row["stream_id"])
        site = self.get("sites", row["site_id"])
        device = self.get("devices", stream["device_id"])
        if site["record_status"] != "confirmed" or device["record_status"] != "confirmed":
            issues.append("unverified_inventory")
        if stream["sensor_family"] != row["sensor_family"]:
            issues.append("family_mismatch")
        if not row["source"]:
            issues.append("no_source")
        if not row["valid_from_utc"]:
            issues.append("no_validity_start")
        if not row["deployment_id"]:
            issues.append("no_deployment")
        else:
            deployment = self.get("deployments", row["deployment_id"])
            if (deployment["device_id"], deployment["site_id"]) != (stream["device_id"], row["site_id"]):
                issues.append("deployment_mismatch")
            if deployment["start_precision"] != "instant" or deployment["end_precision"] == "day":
                issues.append("imprecise_deployment_time")
            if row["valid_from_utc"] < deployment["start_utc"] or (deployment["end_utc"] and
                    (not row["valid_to_utc"] or row["valid_to_utc"] > deployment["end_utc"])):
                issues.append("outside_deployment")
        return issues

    def save_assignment(self, assignment_id, site_id, sensor_family, *, stream_id=None, deployment_id=None,
                        reference_height_m=None, sensor_offset_m=None, baro_corrected="unknown",
                        valid_from_utc="", valid_to_utc="", source="", note="", record_status="unverified"):
        times = []
        for value in (valid_from_utc, valid_to_utc):
            if value:
                _, precision, value = time_value(value, "UTC")
                if precision != "instant":
                    raise ValueError("Measurement validity requires an explicit timestamp with UTC offset.")
            times.append(value)
        if times[1] and times[0] and times[1] <= times[0]:
            raise ValueError("Validity end must follow its start.")
        row = dict(assignment_id=text(assignment_id, "assignment_id", required=True),
                   site_id=text(site_id, "site_id", required=True), sensor_family=text(sensor_family, "sensor_family", required=True),
                   stream_id=stream_id or None, deployment_id=deployment_id or None,
                   reference_height_m=number(reference_height_m, "reference_height_m", -1e6, 1e6),
                   sensor_offset_m=number(sensor_offset_m, "sensor_offset_m", -1e6, 1e6),
                   baro_corrected=choice(baro_corrected, "baro_corrected", ("yes", "no", "unknown")),
                   valid_from_utc=times[0], valid_to_utc=times[1], source=text(source, "source"),
                   note=text(note, "note"), record_status=choice(record_status, "record_status", DEVICE_RECORD_STATES))
        with self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            if record_status == "confirmed":
                issues = self.assignment_issues(row)
                if issues:
                    raise ValueError("Cannot confirm assignment: " + ", ".join(issues))
                if self.connection.execute(
                        "SELECT 1 FROM assignments WHERE stream_id=? AND assignment_id<>? AND record_status='confirmed' "
                        "AND (valid_to_utc='' OR valid_to_utc>?) AND (?='' OR valid_from_utc<?)",
                        (stream_id, assignment_id, times[0], times[1], times[1])).fetchone():
                    raise ValueError("A source stream already has an overlapping confirmed assignment.")
            fields = list(row)
            self.connection.execute(
                f"INSERT INTO assignments ({','.join(fields)}) VALUES ({','.join('?' for _ in fields)}) "
                "ON CONFLICT(assignment_id) DO UPDATE SET " + ",".join(f"{key}=excluded.{key}" for key in fields[1:]), tuple(row.values()))
        return self.get("assignments", assignment_id)
