"""Synthetic local spreadsheet provenance and identity checks."""

import json
import unittest
import zipfile
import xml.etree.ElementTree as ET

from station_management import test_import_existing as fixtures
from station_management.import_existing import import_inventory
from station_management.import_workbook import transfer
from station_management.registry import Registry


class WorkbookTests(unittest.TestCase):
    def setUp(self):
        fixtures.ImportTests.setUp(self)
        import_inventory(self.data, self.database, apply=True)
        self.workbook = self.data / "synthetic-planning.xlsx"

    def write_workbook(self, identifier="synthetic-101", *, extra_secret_column=False):
        fields = ["Nr", "Radar", "Druck", "Hobo", "North", "East", "Gewässer", "Einzugsgebiet", "Landkreis", "Typ", "Gemeinde"]
        values = [identifier, "1", "0", "0", "50", "8", "Synthetic stream", "Synthetic group", "Synthetic district", "Synthetic type", "Synthetic municipality"]
        if extra_secret_column:
            fields.append("AppKey"); values.append("SYNTHETIC-SECRET-MUST-NOT-BE-IMPORTED")
        namespace = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
        sheet = ET.Element("worksheet", xmlns=namespace)
        data = ET.SubElement(sheet, "sheetData")
        for index, row_values in ((2, fields), (3, values)):
            row = ET.SubElement(data, "row", r=str(index))
            for column, value in enumerate(row_values):
                cell = ET.SubElement(row, "c", r=chr(65 + column) + str(index), t="inlineStr")
                ET.SubElement(ET.SubElement(cell, "is"), "t").text = value
        with zipfile.ZipFile(self.workbook, "w") as archive:
            archive.writestr("xl/workbook.xml", '<workbook xmlns="' + namespace + '" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Synthetic" sheetId="1" r:id="rId1"/></sheets></workbook>')
            archive.writestr("xl/_rels/workbook.xml.rels", '<Relationships><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>')
            archive.writestr("xl/worksheets/sheet1.xml", ET.tostring(sheet))

    def test_exact_station_links_preserve_source_fields_and_existing_edits(self):
        self.write_workbook()
        with Registry(self.database) as registry:
            registry.update_site("planned-synthetic-101", name="Reviewed site name")
        report = transfer(self.data, self.workbook)
        self.assertFalse(report["applied"])
        report = transfer(self.data, self.workbook, apply=True)
        self.assertEqual(report["created_source_rows"], 1)
        self.assertEqual(report["device_assignments_created"], 0)
        with Registry(self.database) as registry:
            self.assertEqual(registry.get("sites", "planned-synthetic-101")["name"], "Reviewed site name")
            source = registry.list("source_records")[0]
            payload = json.loads(source["payload_json"])
            self.assertEqual(payload["values"]["Druck"], "0")
            self.assertEqual(payload["values"]["Gemeinde"], "Synthetic municipality")
            self.assertEqual(payload["row"], 3)
            self.assertEqual(registry.list("deployments"), [])
        self.assertEqual(transfer(self.data, self.workbook, apply=True)["preserved_source_rows"], 1)

    def test_unknown_station_cannot_be_guessed_or_partially_imported(self):
        self.write_workbook("unrecognised-source-id")
        with self.assertRaisesRegex(ValueError, "not registered"):
            transfer(self.data, self.workbook, apply=True)
        with Registry(self.database) as registry:
            self.assertEqual(registry.list("source_records"), [])

    def test_unreviewed_key_columns_are_not_copied_into_ordinary_registry_evidence(self):
        self.write_workbook(extra_secret_column=True)
        with self.assertRaisesRegex(ValueError, "Device/key sheets require"):
            transfer(self.data, self.workbook, apply=True)
        with Registry(self.database) as registry:
            self.assertEqual(registry.list("source_records"), [])


if __name__ == "__main__":
    unittest.main()
