"""Explicit public metadata projection; internal records are never serialised."""

import json
import os
from pathlib import Path
import re
import secrets

from .registry import Registry, text
from .storage import private_path


def settings(database):
    with Registry(database) as registry:
        return [dict(row) for row in registry.connection.execute("SELECT * FROM public_sites ORDER BY public_id")]


def configure(database, *, site_id, public_id, label, enabled, release_coordinates=False):
    if not isinstance(public_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{2,63}", public_id):
        raise ValueError("Public ID: 3–64 letters, digits, underscores or hyphens.")
    if type(enabled) is not bool or type(release_coordinates) is not bool:
        raise ValueError("Use boolean publication and coordinate settings.")
    label = text(label, "public label", required=True)
    with Registry(database) as registry:
        with registry.connection:
            registry.connection.execute("BEGIN IMMEDIATE")
            registry.get("sites", site_id)
            previous = registry.connection.execute("SELECT public_id FROM public_sites WHERE site_id=?", (site_id,)).fetchone()
            if previous and previous[0] != public_id:
                raise ValueError("Keep the existing stable public ID, including after withdrawal.")
            registry.connection.execute("INSERT INTO public_sites VALUES (?,?,?,?,?) ON CONFLICT(site_id) DO UPDATE SET label=excluded.label, enabled=excluded.enabled, release_coordinates=excluded.release_coordinates",
                (site_id, public_id, label, int(enabled), int(release_coordinates)))
            registry.connection.execute("UPDATE publication_state SET revision=revision+1 WHERE id=1")
    return {"public_id": public_id, "enabled": enabled}


def projection(database):
    with Registry(database) as registry:
        with registry.connection:
            registry.connection.execute("BEGIN")
            revision = registry.connection.execute("SELECT revision FROM publication_state WHERE id=1").fetchone()[0]
            records = []
            for row in registry.connection.execute("SELECT p.public_id,p.label,p.release_coordinates,s.record_status,s.longitude,s.latitude FROM public_sites p JOIN sites s USING(site_id) WHERE p.enabled=1 ORDER BY p.public_id"):
                item = {"id": row["public_id"], "name": row["label"], "status": row["record_status"]}
                if row["release_coordinates"] and row["longitude"] is not None:
                    item.update(longitude=row["longitude"], latitude=row["latitude"])
                records.append(item)
    return {"schema_version": 1, "revision": revision, "stations": records}


def export(data):
    data = Path(data)
    result = projection(private_path(data, "stations.sqlite3"))
    folder = data / "published/stations"
    folder.mkdir(parents=True, exist_ok=True)
    destination = folder / "catalog.json"
    temporary = folder / ("catalog-" + secrets.token_hex(8) + ".tmp")
    try:
        descriptor = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        with os.fdopen(descriptor, "w") as handle:
            json.dump(result, handle, ensure_ascii=False, allow_nan=False, indent=2)
            handle.flush(); os.fsync(handle.fileno())
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
    return result


def public_catalog(data):
    """Do not serve obsolete, tampered or withdrawn output, even after export failure."""
    expected = projection(private_path(data, "stations.sqlite3"))
    if not expected["stations"]:
        return expected
    path = Path(data) / "published/stations/catalog.json"
    try:
        actual = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError("Public station data are awaiting publication.") from None
    if actual != expected:
        raise ValueError("Public station data are awaiting publication.")
    return expected


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Refresh only the station metadata selected for public export.")
    parser.add_argument("--data", type=Path, required=True)
    args = parser.parse_args()
    result = export(args.data)
    print(json.dumps({"stations": len(result["stations"]), "revision": result["revision"]}))


if __name__ == "__main__":
    main()
