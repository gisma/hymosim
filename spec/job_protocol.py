"""Filesystem messages shared by the local web manager and the analysis worker."""

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import tempfile
from uuid import uuid4

from spec import cases
from spec.pilot_recipe import settings

# "scenario" is a legacy field: every job is a recipe run; the recipe's source names the rainfall.
SCENARIO = "synthetic"


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def store(path, item):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        json.dump(item, stream, indent=2, allow_nan=False)
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def submit(queue, request):
    if not isinstance(request, dict) or request.keys() - {"case", "scenario", "settings"}:
        raise ValueError("Invalid case request")
    if request.get("scenario") != SCENARIO:
        raise ValueError("Unknown scenario")
    case = cases.check_case(request.get("case"))
    cases.runnable(queue.parent, case)
    configured = settings(request.get("settings"))
    queue.mkdir(parents=True, exist_ok=True)
    identifier = uuid4().hex
    item = {"id": identifier, "case": case, "scenario": SCENARIO, "settings": configured,
            "status": "queued", "submitted_at": now(), "updated_at": now()}
    with tempfile.TemporaryDirectory(dir=queue) as name:
        pending = Path(name) / "job"
        pending.mkdir()
        store(pending / "status.json", item)
        pending.rename(queue / identifier)
    return item


def jobs(queue):
    found = []
    for folder in queue.glob("*"):
        if not re.fullmatch(r"[0-9a-f]{32}", folder.name):
            continue
        try:
            record = json.loads((folder / "status.json").read_text(encoding="utf-8"))
            if record.get("id") != folder.name:
                continue
            if record.get("status") == "running":
                try:
                    with (folder / "model.log").open("rb") as handle:
                        handle.seek(max(0, handle.seek(0, 2) - 20000))
                        advances = re.findall(rb"Advance:\s*(\d+(?:\.\d+)?)%", handle.read())
                    if advances:
                        record["progress"] = float(advances[-1])
                except FileNotFoundError:
                    pass
            found.append(record)
        except FileNotFoundError:
            continue

    yield from sorted(found, key=lambda item: item.get("submitted_at", item["updated_at"]), reverse=True)
