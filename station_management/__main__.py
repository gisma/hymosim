"""Run with python3 -m station_management --help."""

import argparse
import json
import sqlite3
import sys

from .registry import CONDITIONS, DEVICE_KINDS, DEVICE_RECORD_STATES, SITE_KINDS, SITE_RECORD_STATES, TABLE_IDS, Registry, default_database


def parser():
    cli = argparse.ArgumentParser(description="Manage Burgwald hardware, sites and deployment history locally.")
    cli.add_argument("--database", default=None, help="SQLite path outside the code repository")
    commands = cli.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="Create the registry once; preserve an existing registry")
    commands.add_parser("migrate", help="Upgrade an older registry, preserving its records")
    station = commands.add_parser("add-station", help="Add an organisational station")
    station.add_argument("--id", dest="station_id", required=True)
    station.add_argument("--name", required=True)
    station.add_argument("--description", default="")
    site = commands.add_parser("add-site", help="Add an actual site; coordinates are WGS84 degrees")
    site.add_argument("--id", dest="site_id", required=True)
    site.add_argument("--name", required=True)
    site.add_argument("--station-id")
    site.add_argument("--kind", choices=SITE_KINDS, default="measurement")
    site.add_argument("--longitude", type=float)
    site.add_argument("--latitude", type=float)
    site.add_argument("--position-method", default="")
    site.add_argument("--accuracy-m", type=float)
    site.add_argument("--description", default="")
    site.add_argument("--record-status", choices=SITE_RECORD_STATES, default="unverified")
    site.add_argument("--source", default="")
    for field in ("watercourse", "drainage-group"):
        site.add_argument("--" + field, default="")
    site.add_argument("--sensor-families", nargs="*", default=[])
    site.add_argument("--model-reference", action="store_true")
    site_update = commands.add_parser("update-site", help="Complete site metadata; preserve locations with deployment history")
    site_update.add_argument("site_id")
    for field in ("name", "station-id", "position-method", "description", "source", "watercourse", "drainage-group"):
        site_update.add_argument("--" + field, default=argparse.SUPPRESS)
    site_update.add_argument("--record-status", choices=SITE_RECORD_STATES, default=argparse.SUPPRESS)
    site_update.add_argument("--kind", choices=SITE_KINDS, default=argparse.SUPPRESS)
    site_update.add_argument("--sensor-families", nargs="*", default=argparse.SUPPRESS)
    site_update.add_argument("--model-reference", action=argparse.BooleanOptionalAction, default=argparse.SUPPRESS)
    for field in ("longitude", "latitude", "accuracy-m"):
        site_update.add_argument("--" + field, type=float, default=argparse.SUPPRESS)
    device = commands.add_parser("add-device", help="Add physical hardware, including an uninstalled spare or gateway")
    device.add_argument("--id", dest="device_id", required=True)
    device.add_argument("--name", required=True)
    device.add_argument("--kind", choices=DEVICE_KINDS, required=True)
    update = commands.add_parser("update-device", help="Change current device metadata or condition")
    update.add_argument("device_id")
    for field in ("manufacturer", "model", "serial-number", "custodian", "notes"):
        device.add_argument("--" + field, default="")
        update.add_argument("--" + field, default=argparse.SUPPRESS)
    device.add_argument("--condition", choices=CONDITIONS, default="unknown")
    update.add_argument("--condition", choices=CONDITIONS, default=argparse.SUPPRESS)
    update.add_argument("--name", default=argparse.SUPPRESS)
    device.add_argument("--record-status", choices=DEVICE_RECORD_STATES, default="unverified")
    device.add_argument("--source", default="")
    update.add_argument("--record-status", choices=DEVICE_RECORD_STATES, default=argparse.SUPPRESS)
    update.add_argument("--source", default=argparse.SUPPRESS)
    deployment = commands.add_parser("deploy", help="Record a device's time at a site without a receiver assignment")
    deployment.add_argument("--id", dest="deployment_id", required=True)
    deployment.add_argument("--device-id", required=True)
    deployment.add_argument("--site-id", required=True)
    deployment.add_argument("--start", dest="started_at", required=True)
    deployment.add_argument("--end", dest="ended_at")
    deployment.add_argument("--date-timezone", default="Europe/Berlin", help="Timezone for calendar-day entries")
    deployment.add_argument("--recorded-by", required=True)
    deployment.add_argument("--source", default="")
    deployment.add_argument("--notes", default="")
    close = commands.add_parser("close-deployment", help="End an open deployment, preserving its original site")
    close.add_argument("deployment_id")
    close.add_argument("--end", dest="ended_at", required=True)
    close.add_argument("--recorded-by", required=True)
    close.add_argument("--source", default="")
    stream = commands.add_parser("add-stream", help="Link a collector source identifier to inventoried hardware")
    for field in ("stream-id", "device-id", "collector", "source-device-id", "sensor-family", "source"):
        stream.add_argument("--" + field, required=True)
    assignment = commands.add_parser("save-assignment", help="Create or update a registry measurement assignment")
    for field in ("assignment-id", "site-id", "sensor-family"):
        assignment.add_argument("--" + field, required=True)
    for field in ("stream-id", "deployment-id"):
        assignment.add_argument("--" + field)
    for field in ("reference-height-m", "sensor-offset-m"):
        assignment.add_argument("--" + field, type=float)
    assignment.add_argument("--baro-corrected", choices=("unknown", "yes", "no"), default="unknown")
    for field in ("valid-from-utc", "valid-to-utc", "source", "note"):
        assignment.add_argument("--" + field, default="")
    assignment.add_argument("--record-status", choices=DEVICE_RECORD_STATES, default="unverified")
    listing = commands.add_parser("list", help="Print internal registry records as JSON")
    listing.add_argument("table", choices=TABLE_IDS)
    show = commands.add_parser("show", help="Print one internal record as JSON")
    show.add_argument("table", choices=TABLE_IDS)
    show.add_argument("identifier")
    return cli


def main(argv=None):
    args = vars(parser().parse_args(argv))
    path = args.pop("database") or default_database()
    command = args.pop("command")
    try:
        if command == "init":
            result = {"created": Registry.initialise(path), "database": str(path)}
        elif command == "migrate":
            result = {"migrated": Registry.migrate(path), "database": str(path)}
        else:
            with Registry(path) as registry:
                if command == "list":
                    result = registry.list(**args)
                elif command == "show":
                    result = registry.get(**args)
                else:
                    operation = {"add-station": registry.add_station, "add-site": registry.add_site,
                                 "add-device": registry.add_device, "update-device": registry.update_device, "update-site": registry.update_site,
                                 "deploy": registry.deploy, "close-deployment": registry.close_deployment,
                                 "add-stream": registry.add_stream, "save-assignment": registry.save_assignment}[command]
                    result = operation(**args)
        print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
    except (ValueError, OSError, sqlite3.Error) as error:
        print(f"Station registry: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
