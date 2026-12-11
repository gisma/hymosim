"""Move single-catchment outputs into the per-case layout (run once; safe to rerun).

Until 30 November 2026 the published layers, the web snapshot and the rainfall event
products existed for station 101 only and sat directly under their folders. With several
catchments each case has its own subfolder (see spec/cases.py):

    published/viewer/<layers>        -> published/viewer/station_101/<layers>
    published/web/workspace.json     -> published/web/station_101/workspace.json (and terrain.png)
    derived/events/<event>/<product> -> derived/events/<case>/<event>/<product>, case from product.json

Only renames are used; apart from emptied event folders nothing is removed.

    python3 -m analysis.run_control.migrate_case_layout [--data ../burgwaldhydro-data]
"""

import argparse
import json
from pathlib import Path
import re

from spec.cases import DATA, DEFAULT_CASE, check_case

EVENT = re.compile(r"\d{8}T\d{4}_\d{8}T\d{4}")


def migrate(data, case=DEFAULT_CASE):
    moved = []
    viewer = data / "published/viewer"
    if (viewer / "grid.json").is_file():
        staging = viewer.with_name("viewer.migrating")
        viewer.rename(staging)
        viewer.mkdir()
        staging.rename(viewer / case)
        moved.append(f"published/viewer -> published/viewer/{case}")
    web = data / "published/web"
    for name in ("workspace.json", "terrain.png"):
        if (web / name).is_file():
            (web / case).mkdir(parents=True, exist_ok=True)
            (web / name).rename(web / case / name)
            moved.append(f"published/web/{name} -> published/web/{case}/{name}")
    events = data / "derived/events"
    for event in sorted(p for p in events.glob("*") if p.is_dir() and EVENT.fullmatch(p.name)):
        for product in sorted(p for p in event.iterdir() if p.is_dir()):
            meta = product / "product.json"
            owner = check_case(json.loads(meta.read_text(encoding="utf-8")).get("case", case)) if meta.is_file() else case
            target = events / owner / event.name / product.name
            if target.exists():
                raise FileExistsError(target)
            target.parent.mkdir(parents=True, exist_ok=True)
            product.rename(target)
            moved.append(f"derived/events/{event.name}/{product.name} -> derived/events/{owner}/{event.name}/{product.name}")
        if not any(event.iterdir()):
            try:
                event.rmdir()   # the emptied event folder
            except OSError:
                pass
    return moved


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=DATA)
    moved = migrate(parser.parse_args().data.resolve())
    print("\n".join(moved) if moved else "Nothing to move; the data directory already uses the per-case layout.")


if __name__ == "__main__":
    main()
