"""Launch an independent core service with optional explicit application context."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from hymosim import __version__
from hymosim.application import load

COMPONENTS = {"web": "webserver.server", "worker": "analysis.run_control.worker",
              "stations": "station_management", "forecast": "analysis.run_control.operational",
              "install": "install.manage"}


def main(argv=None, *, application=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--application", type=Path, default=application)
    parser.add_argument("component", choices=["info", *COMPONENTS])
    parser.add_argument("arguments", nargs=argparse.REMAINDER)
    options = parser.parse_args(argv)
    arguments = options.arguments
    if options.application:
        os.environ["HYMOSIM_APPLICATION"] = str(options.application.expanduser().resolve())
    context = load()
    if options.component == "install" and options.application:
        arguments = ["--application", str(options.application.expanduser().resolve()), *arguments]
    if options.component == "info":
        if arguments:
            parser.error("Unexpected info arguments")
        print(json.dumps({"framework": "HyMoSim", "version": __version__,
                          "core_source": str(Path(__file__).resolve().parents[1]),
                          "application": context["id"], "title": context["title"]}, indent=2))
        return
    # Analysis and R contracts resolve packaged resources relative to this root.
    root = Path(__file__).resolve().parents[1]
    result = subprocess.call([sys.executable, "-B", "-m", COMPONENTS[options.component], *arguments], cwd=root)
    raise SystemExit(result)
