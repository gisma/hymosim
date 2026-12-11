"""Start a disposable local preview containing explicitly synthetic hardware."""

import argparse
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
import signal
import tempfile

from station_management.registry import Registry
from station_management.accounts import Accounts
from webserver.server import WorkspaceHandler


def seed(data):
    """Populate only the caller's empty temporary preview registry."""
    path = data / "private/stations.sqlite3"
    if not Registry.initialise(path):
        raise ValueError("Synthetic preview requires a new empty registry.")
    today = datetime.now(timezone.utc).date()
    recent = (today - timedelta(days=7)).isoformat() + "T09:00:00Z"
    earlier = (today - timedelta(days=30)).isoformat() + "T09:00:00Z"
    with Registry(path) as registry:
        registry.add_station("synthetic-stream", "Example stream station", description="Synthetic preview; not a real station.")
        registry.add_station("synthetic-weather", "Example weather station", description="Synthetic preview; not a real station.")
        for site_id, name, station_id, kind in (
            ("synthetic-stream-site", "Example stream cross-section", "synthetic-stream", "measurement"),
            ("synthetic-former-site", "Example former measuring point", "synthetic-stream", "measurement"),
            ("synthetic-weather-site", "Example weather plot", "synthetic-weather", "measurement"),
            ("synthetic-gateway-site", "Example gateway location", None, "infrastructure"),
        ):
            registry.add_site(site_id, name, station_id=station_id, kind=kind,
                              description="Synthetic example. Actual coordinates have not been recorded.")
        for device_id, name, kind, manufacturer, model, condition in (
            ("synthetic-level", "Example LoRaWAN level sensor", "sensor", "Example manufacturer", "Example level sensor", "serviceable"),
            ("synthetic-logger", "Example offline logger", "logger", "Example manufacturer", "Example logger", "serviceable"),
            ("synthetic-ecowitt", "Example Ecowitt sensor", "sensor", "Ecowitt", "Unspecified example model", "serviceable"),
            ("synthetic-gateway", "Example LoRaWAN gateway", "gateway", "Example manufacturer", "Example gateway", "serviceable"),
            ("synthetic-spare", "Example spare pressure probe", "sensor", "Example manufacturer", "Example pressure probe", "needs_check"),
        ):
            registry.add_device(device_id, name, kind=kind, manufacturer=manufacturer, model=model,
                                condition=condition, custodian="Example field team", notes="Synthetic preview hardware; not a real device.")
        registry.deploy("synthetic-former-deployment", "synthetic-level", "synthetic-former-site", earlier,
                        ended_at=recent, recorded_by="synthetic-operator", source="Synthetic relocation example")
        for device, site in (("synthetic-level", "synthetic-stream-site"), ("synthetic-logger", "synthetic-stream-site"),
                             ("synthetic-ecowitt", "synthetic-weather-site"), ("synthetic-gateway", "synthetic-gateway-site")):
            registry.deploy(device + "-deployment", device, site, recent, recorded_by="synthetic-operator",
                            source="Synthetic field record", notes="Example installation, not a confirmed field deployment.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args()
    def stop_preview(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop_preview)
    with tempfile.TemporaryDirectory(prefix="burgwald-station-preview-") as temporary:
        data = Path(temporary)
        seed(data)
        account_path = data / "private/access.sqlite3"
        Accounts.initialise(account_path)
        with Accounts(account_path) as accounts:
            accounts.add_user("synthetic-admin", "synthetic-preview-only-password", role="admin", must_change=False)
        with ThreadingHTTPServer(("127.0.0.1", args.port), WorkspaceHandler) as server:
            server.data = data
            server.station_demo = True
            print(f"Synthetic station preview: http://127.0.0.1:{server.server_port}/stations", flush=True)
            print("Examples only; edits stay in this temporary preview. Stop with Ctrl+C.", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass


if __name__ == "__main__":
    main()
