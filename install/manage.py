"""Install and operate one local Linux workspace without changing other instances."""

import argparse
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

from station_management import accounts
from station_management.storage import native_root, prepare_inventory, require_private, workspace_lock
from webserver.access import public_origin
from install.transfer import private_file, stopped
from hymosim.application import load as application_context

REPOSITORY = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "hymosim/installation.json"
BASE_PACKAGES = ["python3", "gnupg"]
R_PACKAGES = ["sf", "terra", "readxl", "jsonlite", "curl", "ncdf4", "data.table", "filelock", "openssl", "xml2"]
FULL_PACKAGES = ["r-base", "gdal-bin", "python3-gdal", "python3-numpy", "python3-scipy",
                 "python3-netcdf4", "python3-pyproj", "unzip", "curl", "ca-certificates"] + ["r-cran-" + v.lower() for v in R_PACKAGES]
ENVIRONMENT_KEYS = {
    "TTN_APP_ID", "TTN_REGION", "TTN_API_KEY",
    "METEODOCK_ARCHIVE", "METEODOCK_CLI",
    "BURGWALDHYDRO_METEO_ARCHIVE", "BURGWALDHYDRO_METEO_CLI", "BURGWALDHYDRO_ICON_ARCHIVE",
    "BURGWALDHYDRO_COURSE", "BURGWALDHYDRO_NETWORK",
}


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    require_private(path.parent, directory=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".installation-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(value, handle, indent=2)
            handle.write("\n")
        os.replace(temporary, path)
        require_private(path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def configuration(args):
    data = args.data.expanduser().resolve()
    state = args.state_home.expanduser().resolve()
    if data.is_relative_to(REPOSITORY) or REPOSITORY.is_relative_to(data):
        raise ValueError("Keep the data directory outside the program checkout.")
    if state.is_relative_to(data) or state.is_relative_to(REPOSITORY):
        raise ValueError("Private state must be outside bulk data and the program checkout.")
    if not 1024 <= args.port <= 65535:
        raise ValueError("Choose an unprivileged port between 1024 and 65535.")
    selected = getattr(args, "application", None)
    application = str(selected.expanduser().resolve()) if selected else None
    context = application_context(application) if application else {"id": "generic", "title": "HyMoSim"}
    return {"version": 2, "application": application, "service_prefix": "hymosim" if not application else context["id"],
            "title": context["title"], "repository": str(REPOSITORY), "python": str(Path(sys.executable).absolute()),
            "data": str(data), "state_home": str(state), "port": args.port, "profile": args.profile,
            "itzi_env": str(args.itzi_env.expanduser().resolve()), "public_origin": public_origin(args.public_origin)}


def load_config(path):
    private_file(path)
    config = json.loads(path.read_text(encoding="utf-8"))
    if config.get("version") not in (1, 2) or config.get("repository") != str(REPOSITORY):
        raise ValueError("Configuration belongs to a different checkout or installer version.")
    os.environ["XDG_STATE_HOME"] = config["state_home"]
    os.environ["BURGWALDHYDRO_DATA"] = config["data"]
    return config


def packages(config):
    return BASE_PACKAGES + (FULL_PACKAGES if config["profile"] == "full" else [])


def install_packages(config):
    if not shutil.which("apt-get"):
        raise ValueError("Automatic package installation supports Debian/Ubuntu. Install dependencies manually on other Linux distributions.")
    prefix = [] if os.getuid() == 0 else ["sudo"]
    subprocess.run(prefix + ["apt-get", "update"], check=True)
    subprocess.run(prefix + ["apt-get", "install", "--yes", *packages(config)], check=True)


def probe(command, *, timeout=60):
    try:
        result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def dependencies(config):
    checks = {"Python >= 3.10 with SQLite": sys.version_info >= (3, 10) and probe(
        [config["python"], "-c", "import sqlite3, ssl, fcntl"]),
        "GnuPG with loopback passphrase input": probe(["gpg", "--dump-options"])}
    if config["profile"] == "full":
        scientific_probe = (
            "from osgeo import gdal, ogr, osr; import numpy, scipy, netCDF4, pyproj; "
            "raster=gdal.GetDriverByName('MEM').Create('',1,1,1,gdal.GDT_Float32); "
            "raster.GetRasterBand(1).WriteArray(numpy.ones((1,1),dtype=numpy.float32)); "
            "assert raster.ReadAsArray()[0,0] == 1")
        checks["Worker Python: GDAL/NumPy raster I/O, SciPy, NetCDF4, PyProj"] = probe(
            [config["python"], "-c", scientific_probe])
        checks["GIS Python: GDAL/NumPy raster I/O, SciPy, NetCDF4, PyProj"] = probe(
            ["/usr/bin/python3", "-c", scientific_probe])
        checks["GDAL command-line tools"] = probe(["gdalinfo", "--version"])
        expression = "quit(status=if(all(vapply(c(" + ",".join(json.dumps(v) for v in R_PACKAGES) + "),requireNamespace,logical(1),quietly=TRUE))) 0 else 1)"
        checks["R spatial and acquisition packages"] = probe(["Rscript", "--vanilla", "-e", expression])
        env = Path(config["itzi_env"])
        checks["GRASS >= 8.4"] = probe([str(env / "bin/grass"), "--config", "version"]) and grass_version(env)
        checks["Itzi 26.6 (existing case runtime)"] = probe(
            [str(env / "bin/python"), "-c", "from importlib.metadata import version; assert version('itzi') == '26.6'"])
    return checks


def grass_version(env):
    result = subprocess.run([str(env / "bin/grass"), "--config", "version"], capture_output=True, text=True)
    match = re.match(r"(\d+)\.(\d+)", result.stdout.strip())
    return result.returncode == 0 and bool(match) and tuple(map(int, match.groups())) >= (8, 4)


def report_checks(config):
    checks = dependencies(config)
    for label, good in checks.items():
        print(f"{'OK' if good else 'MISSING'}: {label}")
    return all(checks.values())


def setup(args):
    config = configuration(args)
    os.environ["XDG_STATE_HOME"] = config["state_home"]
    path = args.config.expanduser().absolute()
    if path.resolve().is_relative_to(REPOSITORY) or path.resolve().is_relative_to(Path(config["data"])):
        raise ValueError("Keep installation configuration outside the program checkout and bulk data.")
    if path.exists():
        existing = load_config(path)
        if existing != config:
            raise ValueError("An installation with different settings already exists. Use a separate --config file.")
    print(f"Program: {REPOSITORY}\nData: {config['data']}\nPrivate state: {native_root(config['data'])}")
    print(f"Profile: {config['profile']}; local URL: http://127.0.0.1:{config['port']}/")
    print("System package command: " + shlex.join(["sudo", "apt-get", "install", *packages(config)]))
    if config["profile"] == "full":
        print("Itzi setup: " + shlex.join(["bash", str(REPOSITORY / "analysis/modelling/dynamic/itzi/setup_env.sh"), config["itzi_env"]]))
    if args.command == "plan":
        return 0
    if args.system_packages:
        install_packages(config)
    if args.prepare_itzi:
        if config["profile"] != "full":
            raise ValueError("--prepare-itzi requires the full profile.")
        subprocess.run(["bash", str(REPOSITORY / "analysis/modelling/dynamic/itzi/setup_env.sh"), config["itzi_env"]], check=True)
    if not report_checks(config):
        raise ValueError("Required runtime dependencies are missing. No installation configuration or service was written.")
    stopped(config["data"])
    with workspace_lock(config["data"], exclusive=True):
        Path(config["data"]).mkdir(parents=True, exist_ok=True)
        root = prepare_inventory(config["data"])
        # An imported account store is preserved; only a genuinely empty store
        # receives a new temporary administrator password.
        password = accounts.provision(Path(config["data"]), root)
        origin = root / "public-origin.txt"
        if config["public_origin"]:
            descriptor = os.open(origin, os.O_CREAT | os.O_TRUNC | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
            with os.fdopen(descriptor, "w") as handle:
                handle.write(config["public_origin"] + "\n")
            require_private(origin)
        else:
            origin.unlink(missing_ok=True)
        atomic_json(path, config)
        if password:
            print(f"Initial administrator password (read locally, change on first sign-in): {password}")
    if args.services != "none":
        services(config, path, "prepare")
        if args.services == "start":
            services(config, path, "start")
    print("Installed. Check: " + shlex.join([config["python"], "-B", "-m", "install.manage", "--config", str(path), "check"]))
    print("Public tunnelling, external collectors and optional shared weather archives require their own operator configuration.")
    return 0


def runtime_environment(config):
    environment = dict(os.environ)
    environment.update(XDG_STATE_HOME=config["state_home"], BURGWALDHYDRO_DATA=config["data"])
    # A previous shell's public origin must not silently configure a new host.
    environment.pop("BURGWALDHYDRO_PUBLIC_ORIGIN", None)
    environment.pop("HYMOSIM_APPLICATION", None)
    if config.get("application"):
        application_context(config["application"])
        environment["HYMOSIM_APPLICATION"] = config["application"]
    source = native_root(config["data"], config["state_home"]) / "secrets/runtime.env"
    if source.exists():
        private_file(source)
        if source.stat().st_size > 64 * 1024:
            raise ValueError("Runtime environment file exceeds 64 KiB.")
        for line in source.read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            name, separator, value = line.partition("=")
            name, value = name.strip(), value.strip()
            if not separator or name not in ENVIRONMENT_KEYS:
                raise ValueError("Runtime environment contains an unsupported variable. See install/README.md.")
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            environment[name] = value
    return environment


def runtime_command(config, role):
    command = [config["python"], "-B", "-m",
               "webserver.server" if role == "web" else "analysis.run_control.worker", "--data", config["data"]]
    if role == "web":
        command += ["--port", str(config["port"])]
        if config["public_origin"]:
            command += ["--public-origin", config["public_origin"]]
    else:
        if config["profile"] != "full":
            raise ValueError("The workspace profile has no scientific worker. Install the full profile for analysis.")
        env = Path(config["itzi_env"])
        command += ["--watch", "--rscript", shutil.which("Rscript") or "Rscript",
                    "--gis-python", "/usr/bin/python3", "--grass", str(env / "bin/grass"), "--itzi", str(env / "bin/itzi")]
    return command


def unit_value(value):
    value = str(value)
    if any(c in value for c in "\n\r\0"):
        raise ValueError("Service paths must not contain control characters.")
    return value.replace("%", "%%")


def quote_unit(value):
    value = unit_value(value)
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("$", "$$") + '"'


def unit_files(config, path):
    unit_dir = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "systemd/user"
    identifier = native_root(config["data"]).name
    roles = ("web", "worker") if config["profile"] == "full" else ("web",)
    # WorkingDirectory is a path value. ExecStart is parsed as a list of words.
    result = {}
    prefix = config.get("service_prefix", "burgwaldhydro")
    title = unit_value(config.get("title", "Burgwaldhydro"))
    for role in roles:
        command = [config["python"], "-B", "-m", "install.manage", "--config", str(path), "run", role]
        text = f"""# {title} installation: {path}
[Unit]
Description={title} {role} ({identifier})

[Service]
Type=simple
WorkingDirectory={unit_value(REPOSITORY)}
ExecStart={' '.join(quote_unit(v) for v in command)}
UMask=0077
Restart=on-failure
RestartSec=20
TimeoutStopSec=30

[Install]
WantedBy=default.target
"""
        result[unit_dir / f"{prefix}-{identifier}-{role}.service"] = text
    return result


def active_jobs(data):
    for status in (Path(data) / "jobs").glob("*/status.json"):
        if json.loads(status.read_text(encoding="utf-8")).get("status") == "running":
            return True
    return False


def services(config, path, action):
    units = unit_files(config, path)
    for destination, content in units.items():
        if destination.is_symlink():
            raise ValueError("Service paths must not be symlinks.")
        if destination.exists():
            existing = destination.read_text(encoding="utf-8")
            if action == "prepare":
                existing = existing.replace(f"WorkingDirectory={quote_unit(REPOSITORY)}\n",
                                            f"WorkingDirectory={unit_value(REPOSITORY)}\n", 1)
            if existing != content:
                raise ValueError("A service with different settings exists. Review it before replacing it.")
        if action != "prepare" and not destination.is_file():
            raise ValueError("Prepare this installation's services first.")
    if action == "prepare":
        for destination, content in units.items():
            destination.parent.mkdir(parents=True, exist_ok=True)
            descriptor = os.open(destination, os.O_CREAT | os.O_TRUNC | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
            with os.fdopen(descriptor, "w") as handle:
                handle.write(content)
            print(f"Prepared: {destination}")
        return
    names = [path.name for path in units]
    if action == "stop" and active_jobs(config["data"]):
        raise ValueError("A model job is running. Let it finish before stopping the worker.")
    if action == "start":
        if not report_checks(config):
            raise ValueError("Runtime checks failed; services were not started.")
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
        subprocess.run(["systemctl", "--user", "enable", "--now", *names], check=True)
    else:
        subprocess.run(["systemctl", "--user", action if action == "stop" else "status", *names], check=True)


def check(config):
    good = report_checks(config)
    root = native_root(config["data"])
    for name in ("stations.sqlite3", "access.sqlite3"):
        private_file(root / name)
    require_private(root, directory=True)
    from station_management.registry import Registry
    with Registry(root / "stations.sqlite3"), accounts.Accounts(root / "access.sqlite3"):
        print("OK: private inventory and accounts")
    runtime_environment(config)
    data = Path(config["data"])
    print(f"Scientific data: {'present' if (data / 'static').exists() else 'not imported; station administration remains usable'}")
    return 0 if good else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--application", type=Path, help="Persist an explicit installed application definition")
    commands = parser.add_subparsers(dest="command")
    for name in ("plan", "setup"):
        command = commands.add_parser(name)
        command.add_argument("--data", type=Path)
        command.add_argument("--state-home", type=Path, default=Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")))
        command.add_argument("--profile", choices=("full", "workspace"), default="full")
        command.add_argument("--port", type=int, default=8765)
        command.add_argument("--public-origin")
        command.add_argument("--itzi-env", type=Path, default=Path.home() / ".local/share/hymosim/itzi-env")
        command.add_argument("--system-packages", action="store_true", help="Install required Debian/Ubuntu packages using apt.")
        command.add_argument("--prepare-itzi", action="store_true", help="Run the existing pinned Itzi setup with your conda/mamba installation.")
        command.add_argument("--services", choices=("none", "prepare", "start"), default="prepare")
    commands.add_parser("check")
    commands.add_parser("info", help="Show local paths and URL, never secret values.")
    run = commands.add_parser("run")
    run.add_argument("role", choices=("web", "worker"))
    service = commands.add_parser("service")
    service.add_argument("action", choices=("prepare", "start", "stop", "status"))
    args = parser.parse_args()
    context = application_context(args.application) if args.application else {"id": "generic"}
    namespace = "hymosim" if context["id"] == "generic" else context["id"]
    if args.config is None:
        args.config = Path(os.environ.get("XDG_CONFIG_HOME", Path.home()/".config"))/namespace/"installation.json"
    if args.command in ("plan", "setup") and args.data is None:
        args.data = Path.home()/".local/share"/namespace/"data"
    if args.command is None:
        parser.print_help()
        return 0
    if not sys.platform.startswith("linux") or sys.version_info < (3, 10):
        parser.error("Linux with Python 3.10 or newer is required.")
    try:
        if args.command in ("plan", "setup"):
            return setup(args)
        path = args.config.expanduser().absolute()
        config = load_config(path)
        if args.command == "info":
            print(json.dumps({**config, "private_directory": str(native_root(config["data"]))}, indent=2))
            return 0
        if args.command == "check":
            return check(config)
        if args.command == "service":
            services(config, path, args.action)
            return 0
        command = runtime_command(config, args.role)
        if args.role == "worker" and not report_checks(config):
            raise ValueError("Worker runtime checks failed.")
        os.chdir(REPOSITORY)
        os.execve(command[0], command, runtime_environment(config))
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Installation failed: {error}\n")


if __name__ == "__main__":
    sys.exit(main())
