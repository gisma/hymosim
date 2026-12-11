"""Local operator access to the independent station registry."""

from datetime import datetime, timezone

from station_management.registry import CONDITIONS, DEVICE_KINDS, DEVICE_RECORD_STATES, SITE_KINDS, SITE_RECORD_STATES, TABLE_IDS, Registry
from station_management import publication
from station_management.storage import private_path
from station_management.projections import assignments


COMMANDS = {
    "/api/stations/add-station": "add_station",
    "/api/stations/add-site": "add_site",
    "/api/stations/update-site": "update_site",
    "/api/stations/add-device": "add_device",
    "/api/stations/update-device": "update_device",
    "/api/stations/deploy": "deploy",
    "/api/stations/close-deployment": "close_deployment",
    "/api/stations/add-stream": "add_stream",
    "/api/stations/save-assignment": "save_assignment",
}
WRITE_ROUTES = {"/api/stations/init", "/api/stations/publication", *COMMANDS}


def registry_path(data):
    return private_path(data, "stations.sqlite3")


def snapshot(data, *, demo=False):
    path = registry_path(data)
    result = {"initialised": path.exists(), "demo": demo,
              "as_of_utc": datetime.now(timezone.utc).isoformat(),
              "device_kinds": DEVICE_KINDS, "conditions": CONDITIONS, "site_kinds": SITE_KINDS,
              "device_record_states": DEVICE_RECORD_STATES, "site_record_states": SITE_RECORD_STATES,
              **{table: [] for table in TABLE_IDS}}
    if result["initialised"]:
        with Registry(path) as registry:
            for table in TABLE_IDS:
                result[table] = registry.list(table)
        issues = {row["assignment_id"]: row["issues"].split(",") if row["issues"] else [] for row in assignments(data)}
        for row in result["assignments"]:
            row["issues"] = issues[row["assignment_id"]]
        result["publication"] = publication.settings(path)
    return result


def apply(data, route, body):
    if not isinstance(body, dict):
        raise ValueError("Send a JSON object with the form fields.")
    if route == "/api/stations/init":
        if body:
            raise ValueError("Initialisation does not accept extra settings.")
        return {"created": Registry.initialise(registry_path(data))}
    if route == "/api/stations/publication":
        result = publication.configure(registry_path(data), **body)
        publication.export(data)
        return result
    if route not in COMMANDS:
        raise ValueError("Unknown station action.")
    with Registry(registry_path(data)) as registry:
        try:
            result = getattr(registry, COMMANDS[route])(**body)
        except TypeError as error:
            raise ValueError("Missing or unexpected form fields.") from error
    publication.export(data)
    return result
