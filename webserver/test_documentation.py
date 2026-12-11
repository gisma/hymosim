"""Bilingual manual contracts and authenticated delivery; no scientific data needed."""

from http.server import ThreadingHTTPServer
from pathlib import Path
import json
import hashlib
import re
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import build_opener, HTTPRedirectHandler

from webserver.server import WorkspaceHandler
from webserver.test_support import signed_in

from hymosim.application import manual_directory
OUTPUT = manual_directory()

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None

class DocumentationTests(unittest.TestCase):
    def test_translations_have_matching_chapters_and_complete_reference_links(self):
        manuals = [json.loads((OUTPUT / f'manual.{language}.json').read_text()) for language in ('en', 'de')]
        self.assertEqual([item['id'] for item in manuals[0]['chapters']], [item['id'] for item in manuals[1]['chapters']])
        self.assertEqual(manuals[0]['revision'], manuals[1]['revision'])
        manifest = json.loads((OUTPUT / 'manifest.json').read_text())
        self.assertEqual(manifest['revision'], manuals[0]['revision'])
        self.assertTrue({'burgwaldhydro-manual.en.pdf', 'burgwaldhydro-manual.de.pdf'} <= {item['path'] for item in manifest['files']})
        for item in manifest['files']:
            self.assertEqual(hashlib.sha256((OUTPUT / item['path']).read_bytes()).hexdigest(), item['sha256'])
        for manual in manuals:
            markup = ''.join(chapter['html'] for chapter in manual['chapters'])
            anchors = set(re.findall(r'id="([^"]+)"', markup)) | {chapter['id'] for chapter in manual['chapters']}
            references = set(re.findall(r'href="#([^"]+)"', markup))
            self.assertFalse(references - anchors)
            self.assertEqual(len([value for value in anchors if value.startswith('source-')]), manual['source_count'])
            self.assertNotIn('{{', markup)
            for product in ('dwd.stations-rs05', 'dwd.radolan-yw', 'dwd.radolan-rw', 'dwd.icon-d2', 'dwd.icon-d2-forecast'):
                self.assertIn(product, markup)

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), WorkspaceHandler)
        self.server.data = Path(self.temporary.name)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = 'http://127.0.0.1:' + str(self.server.server_port)
        self.client, _ = signed_in(self.server.data, self.base, role='viewer')

    def test_viewers_can_read_both_pdf_editions_and_help(self):
        for path in ('/help', '/help.js', '/help.css', '/manual/en.json', '/manual/de.json', '/manual/en.html', '/manual/de.html'):
            with self.client.open(self.base + path) as response:
                self.assertEqual(response.status, 200)
        for language in ('en', 'de'):
            with self.client.open(self.base + f'/manual/{language}.pdf') as response:
                self.assertEqual(response.headers.get_content_type(), 'application/pdf')
                self.assertTrue(response.read().startswith(b'%PDF-'))

    def test_internal_manual_is_private_and_file_routes_are_allowlisted(self):
        anonymous = build_opener(NoRedirect())
        for path in ('/help', '/manual/en.pdf', '/manual/de.json'):
            with self.assertRaises(HTTPError) as error:
                anonymous.open(self.base + path)
            self.assertEqual(error.exception.code, 303)
            self.assertTrue(error.exception.headers['Location'].startswith('/login?next='))
        for path in ('/manual/fr.pdf', '/manual/manifest.json', '/manual/../../AGENTS.md'):
            with self.assertRaises(HTTPError) as error:
                self.client.open(self.base + path)
            self.assertEqual(error.exception.code, 404)
