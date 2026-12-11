"""Preserve local planning workbook rows privately and link existing station IDs.

No device/site assignment or physical deployment is inferred. This deliberately
accepts the known planning workbook format, not credential or device-key sheets.
"""

import argparse
import hashlib
import json
from pathlib import Path
import posixpath
import sqlite3
import xml.etree.ElementTree as ET
import zipfile

from .registry import Registry
from .storage import private_path

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def rows(path):
    with zipfile.ZipFile(path) as archive:
        strings = []
        if "xl/sharedStrings.xml" in archive.namelist():
            strings = ["".join(node.itertext()) for node in ET.fromstring(archive.read("xl/sharedStrings.xml")).findall("m:si", NS)]
        relationships = {node.attrib["Id"]: node.attrib["Target"] for node in ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))}
        result = []
        for sheet in ET.fromstring(archive.read("xl/workbook.xml")).find("m:sheets", NS):
            target = relationships[sheet.attrib["{" + REL + "}id"]]
            target = target.lstrip("/") if target.startswith("/") else posixpath.normpath("xl/" + target)
            header = None
            for row in ET.fromstring(archive.read(target)).findall("m:sheetData/m:row", NS):
                cells = {}
                for cell in row.findall("m:c", NS):
                    column = "".join(char for char in cell.attrib["r"] if char.isalpha())
                    value = cell.find("m:v", NS)
                    if cell.find("m:f", NS) is not None:
                        raise ValueError("Planning workbook formulas need review before import.")
                    if cell.attrib.get("t") == "s" and value is not None:
                        cells[column] = strings[int(value.text)]
                    elif cell.attrib.get("t") == "inlineStr":
                        cells[column] = "".join(cell.find("m:is", NS).itertext())
                    else:
                        cells[column] = value.text if value is not None else None
                if not any(value is not None and value.strip() for value in cells.values()):
                    continue
                if header is None:
                    header = {column: value for column, value in cells.items() if value}
                    expected = {"Nr", "Radar", "Druck", "Hobo", "North", "East", "Gewässer", "Einzugsgebiet"}
                    allowed = expected | {"Landkreis", "Typ", "Gemeinde"}
                    if not expected.issubset(set(header.values())) or not set(header.values()).issubset(allowed) or len(header) != len(set(header.values())):
                        raise ValueError("This is not the known Burgwald planning workbook format. Device/key sheets require a reviewed field mapping.")
                    continue
                result.append({"sheet": sheet.attrib["name"], "row": int(row.attrib["r"]),
                               "values": {name: cells.get(column) for column, name in header.items()}})
        return result


def transfer(data, workbook, *, apply=False, database=None):
    workbook = Path(workbook).expanduser().resolve()
    payload = rows(workbook)
    digest = hashlib.sha256(workbook.read_bytes()).hexdigest()
    dataset = "burgwald-planning-workbook:" + digest
    database = database or private_path(data, "stations.sqlite3")
    with Registry(database) as registry:
        stations = {row["station_id"] for row in registry.list("stations")}
        sites = registry.list("sites")
        linked = []
        for row in payload:
            values = row["values"]
            identifier = (values["Nr"] or "").strip()
            if identifier:
                if identifier not in stations:
                    raise ValueError("A workbook station identifier is not registered. Review it before transferring this workbook.")
                table, target = "stations", identifier
            else:
                try:
                    longitude = float((values["East"] or "").replace(",", "."))
                    latitude = float((values["North"] or "").replace(",", "."))
                except ValueError as error:
                    raise ValueError("An unnumbered source row has no usable position for provenance matching.") from error
                matches = [site for site in sites if site["station_id"] is None and (site["longitude"], site["latitude"]) == (longitude, latitude)]
                if len(matches) != 1:
                    raise ValueError("An unnumbered source row cannot be matched uniquely. No identity was guessed.")
                table, target = "sites", matches[0]["site_id"]
            linked.append((row, table, target))
        report = {"applied": False, "source_rows": len(linked), "station_links": sum(table == "stations" for _, table, _ in linked),
                  "unnumbered_site_links": sum(table == "sites" for _, table, _ in linked),
                  "created_source_rows": 0, "preserved_source_rows": 0, "device_assignments_created": 0}
        if not apply:
            return report
        with registry.connection:
            registry.connection.execute("BEGIN IMMEDIATE")
            for row, table, target in linked:
                key = row["sheet"] + ":" + str(row["row"])
                previous = registry.connection.execute("SELECT 1 FROM source_records WHERE dataset_id=? AND record_key=?", (dataset, key)).fetchone()
                if previous:
                    report["preserved_source_rows"] += 1
                    continue
                identity = hashlib.sha256((dataset + "\0" + key).encode()).hexdigest()
                registry.connection.execute("INSERT INTO source_records VALUES (?,?,?,?,?)",
                                            (identity, dataset, key, str(workbook), json.dumps(row, ensure_ascii=False, sort_keys=True)))
                registry.connection.execute("INSERT INTO import_records VALUES (?,?,?,?,?,strftime('%Y-%m-%dT%H:%M:%fZ','now'))",
                                            (dataset, key, table, target, str(workbook)))
                report["created_source_rows"] += 1
        report["applied"] = True
        return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--workbook", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        print(json.dumps(transfer(args.data, args.workbook, apply=args.apply), indent=2))
    except (ValueError, KeyError, OSError, sqlite3.Error, zipfile.BadZipFile) as error:
        parser.exit(2, f"Workbook transfer: {error}\n")
