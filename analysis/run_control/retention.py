"""Rotate only expired automatic forecast jobs, with one day in recoverable trash."""

import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import shutil

from spec.job_protocol import jobs, store

FINISHED = {"completed", "review", "failed", "cancelled", "interrupted"}


def rotate(data, days=7, *, now=None, dry_run=False):
    if type(days) is not int or not 1 <= days <= 365:
        raise ValueError("Retention must be between 1 and 365 days.")
    data = Path(data).resolve()
    moment = now or datetime.now(timezone.utc)
    queue, trash = data / "jobs", data / "trash/forecast-retention"
    report = {"retention_days": days, "scope": "automatic", "dry_run": dry_run, "moved": [], "purged": []}
    for record in jobs(queue):
        if not record.get("operational") or record.get("retention_protected") or record["status"] not in FINISHED:
            continue
        ended = datetime.fromisoformat(record["updated_at"].replace("Z", "+00:00"))
        if ended.tzinfo is None or moment-ended < timedelta(days=days):
            continue
        folder = queue / record["id"]
        if (folder / "manual-retention.request").is_file():
            continue
        if folder.is_symlink() or folder.resolve().parent != queue.resolve():
            raise ValueError("Retention job is outside its queue.")
        destination = trash / record["id"]
        if destination.exists():
            raise ValueError("Retention trash destination already exists.")
        report["moved"].append(record["id"])
        if not dry_run:
            trash.mkdir(parents=True, exist_ok=True)
            # The worker holds this same lock for an executing or publishing job.
            import fcntl
            with (folder / "worker.lock").open("a") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    report["moved"].pop()
                    continue
                latest = json.loads((folder / "status.json").read_text())
                if latest["status"] not in FINISHED or latest.get("retention_protected") or (folder / "manual-retention.request").is_file():
                    report["moved"].pop()
                    continue
                folder.rename(destination)
                store(destination / "retention-moved.json", {"id": record["id"], "moved_utc": moment.isoformat(),
                      "purge_after_utc": (moment+timedelta(days=1)).isoformat(), "scope": "automatic"})
    for folder in trash.glob("*"):
        if not re.fullmatch(r"[a-f0-9]{32}", folder.name) or folder.is_symlink() or not folder.is_dir():
            continue
        marker = folder / "retention-moved.json"
        if not marker.is_file():
            continue
        entry = json.loads(marker.read_text())
        if entry.get("id") != folder.name or entry.get("scope") != "automatic":
            continue
        if moment < datetime.fromisoformat(entry["purge_after_utc"]):
            continue
        report["purged"].append(folder.name)
        if not dry_run:
            shutil.rmtree(folder)
    if not dry_run:
        root = data / "operations"
        root.mkdir(parents=True, exist_ok=True)
        store(root / "retention-status.json", {**report, "checked_utc": moment.isoformat()})
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    print(json.dumps(rotate(args.data, args.days, dry_run=args.dry_run)))
