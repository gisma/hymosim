"""Shared text-library contracts; data identifiers are never translation input."""

import ast
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import tempfile
import unittest

from station_management.registry import Registry
from webserver.monitoring import pipeline

ROOT = Path(__file__).parent


class Labels(HTMLParser):
    def __init__(self):
        super().__init__()
        self.keys = set()

    def handle_starttag(self, tag, attributes):
        self.keys.update(value for name, value in attributes if name in
                         ("data-i18n", "data-i18n-title", "data-i18n-aria-label", "data-i18n-placeholder"))


class TextLibraryTests(unittest.TestCase):
    def setUp(self):
        self.catalogs = {language: json.loads((ROOT / f"i18n/app.{language}.json").read_text())
                         for language in ("en", "de")}

    def test_catalogs_match_in_messages_placeholders_and_help_structure(self):
        english, german = (self.catalogs[lang]["messages"] for lang in ("en", "de"))
        self.assertEqual(english.keys(), german.keys())
        for key in english:
            self.assertTrue(english[key] and german[key], key)
            self.assertEqual(set(re.findall(r"\{\w+\}", english[key])),
                             set(re.findall(r"\{\w+\}", german[key])), key)
        self.assertEqual(self.catalogs["en"]["help"]["topics"].keys(),
                         self.catalogs["de"]["help"]["topics"].keys())
        self.assertEqual({p.name for p in (ROOT / "i18n").glob("*.json")},
                         {"app.en.json", "app.de.json"})

    def test_all_pages_share_the_same_library_and_static_messages_are_complete(self):
        for page in ("login", "public", "workspace", "stations", "accounts", "models", "weather", "help", "settings"):
            source = (ROOT / f"static/{page}.html").read_text()
            self.assertIn('lang="en"', source, page)
            self.assertIn('src="/station-i18n.js"', source, page)
            self.assertIn('id="station-language"', source, page)
            labels = Labels(); labels.feed(source)
            self.assertTrue(labels.keys, page)
            self.assertFalse(labels.keys - self.catalogs["en"]["messages"].keys(), page)

    def test_literal_frontend_message_calls_have_translations(self):
        pattern = r"\b(?:T|t|loginT|publicT)\(\s*((?:\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'))"
        for script in (ROOT / "static").glob("*.js"):
            for token in re.findall(pattern, script.read_text()):
                key = ast.literal_eval(token)
                self.assertIn(key, self.catalogs["en"]["messages"], f"{script.name}: {key}")

    def test_public_model_help_separates_basic_and_scientific_text_in_both_languages(self):
        editions = [self.catalogs[language]["help"]["public_model"]["topics"] for language in ("en", "de")]
        self.assertEqual(editions[0].keys(), editions[1].keys())
        self.assertEqual(set(editions[0]), {"itzi", "rain", "infiltration", "maps", "time", "flow", "budget", "soil", "overview"})
        for topics in editions:
            for topic in topics.values():
                self.assertTrue(topic["title"])
                self.assertEqual(len(topic["basic"]), 2)
                self.assertEqual(len(topic["science"]), 2)
                self.assertTrue(topic["sources"])
                self.assertTrue(all(source["url"].startswith("https://") and source["label"] for source in topic["sources"]))

    def test_pipeline_messages_are_structured_and_preserve_english_compatibility(self):
        with tempfile.TemporaryDirectory() as temporary:
            data = Path(temporary)
            Registry.initialise(data / "private/stations.sqlite3")
            with Registry(data / "private/stations.sqlite3") as registry:
                registry.add_station("SYNTHETIC-ID", "Synthetic untranslated name")
            rows = pipeline(data)
        structured = [row for row in rows if "detail_message" in row]
        self.assertTrue(structured)
        def verify(message):
            self.assertIn(message["key"], self.catalogs["en"]["messages"])
            self.assertEqual(set(re.findall(r"\{(\w+)\}", message["key"])), set(message["values"]))
            for value in message["values"].values():
                if isinstance(value, dict): verify(value)
                elif isinstance(value, list):
                    for child in value:
                        if isinstance(child, dict): verify(child)
        for row in structured:
            verify(row["detail_message"])
            self.assertIsInstance(row["detail"], str)
        station = next(row for row in rows if row["product"] == "Station registry")
        self.assertIn("1 stations", station["detail"])
        self.assertEqual(station["detail_message"]["values"]["stations"], 1)


if __name__ == "__main__":
    unittest.main()
