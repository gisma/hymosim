"""Application-owned manual delivery with synthetic resources, no regional checkout."""
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import build_opener, HTTPRedirectHandler

from webserver.server import WorkspaceHandler
from webserver.test_support import signed_in


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class DocumentationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.definition = self.root / 'application.json'
        self.context = {'schema_version': 1, 'id': 'synthetic_manual', 'title': 'Synthetic application',
                        'default_case': 'station_manual', 'forecast_cases': [],
                        'manual_directory': 'first', 'manual_pdf_basename': 'first-guide'}
        self.definition.write_text(json.dumps(self.context))
        for directory, basename in (('first', 'first-guide'), ('second', 'second-guide')):
            output = self.root / directory
            output.mkdir()
            for language in ('en', 'de'):
                document = {'schema_version': 1, 'language': language, 'title': directory + ' ' + language,
                            'revision': directory, 'chapters': [], 'source_count': 0, 'groups': [],
                            'pdf': '/manual/' + language + '.pdf'}
                (output / f'manual.{language}.json').write_text(json.dumps(document))
                (output / f'manual.{language}.html').write_text('<html><title>Synthetic manual</title></html>')
                (output / f'{basename}.{language}.pdf').write_bytes(b'%PDF-1.4\n% synthetic transport fixture only\n%%EOF\n')
        environment = patch.dict('os.environ', {'HYMOSIM_APPLICATION': str(self.definition)})
        environment.start(); self.addCleanup(environment.stop)
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), WorkspaceHandler)
        self.server.data = self.root / 'data'
        thread = Thread(target=self.server.serve_forever, daemon=True); thread.start()
        self.addCleanup(self.server.server_close); self.addCleanup(self.server.shutdown)
        self.base = 'http://127.0.0.1:' + str(self.server.server_port)
        self.client, _ = signed_in(self.server.data, self.base, role='viewer')

    def test_application_owned_manual_and_pdf_basename_are_selected(self):
        for directory in ('first', 'second'):
            self.definition.write_text(json.dumps(self.context | {'manual_directory': directory, 'manual_pdf_basename': directory + '-guide'}))
            for language in ('en', 'de'):
                with self.client.open(self.base + f'/manual/{language}.json') as response:
                    self.assertEqual(json.load(response)['title'], directory + ' ' + language)
                with self.client.open(self.base + f'/manual/{language}.pdf') as response:
                    self.assertEqual(response.headers.get_content_type(), 'application/pdf')
                    self.assertTrue(response.read().startswith(b'%PDF-'))

    def test_viewers_can_read_both_pdf_editions_and_help(self):
        for path in ('/help', '/help.js', '/help.css', '/manual/en.json', '/manual/de.json', '/manual/en.html', '/manual/de.html'):
            with self.client.open(self.base + path) as response:
                self.assertEqual(response.status, 200)
        for language in ('en', 'de'):
            with self.client.open(self.base + f'/manual/{language}.pdf') as response:
                self.assertTrue(response.read().startswith(b'%PDF-'))

    def test_unavailable_application_manual_has_no_regional_fallback(self):
        self.definition.write_text(json.dumps(self.context | {'manual_directory': 'absent'}))
        with self.assertRaises(HTTPError) as error:
            self.client.open(self.base + '/manual/en.pdf')
        self.assertEqual(error.exception.code, 404)

    def test_internal_manual_is_private_and_file_routes_are_allowlisted(self):
        anonymous = build_opener(NoRedirect())
        for path in ('/help', '/manual/en.pdf', '/manual/de.json'):
            with self.assertRaises(HTTPError) as error:
                anonymous.open(self.base + path)
            self.assertEqual(error.exception.code, 303)
        for path in ('/manual/fr.pdf', '/manual/manifest.json', '/manual/../../AGENTS.md'):
            with self.assertRaises(HTTPError) as error:
                self.client.open(self.base + path)
            self.assertEqual(error.exception.code, 404)


if __name__ == '__main__':
    unittest.main()
