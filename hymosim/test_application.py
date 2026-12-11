"""Independent application selection: no regional imports, network or real data."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from hymosim.application import load

ROOT = Path(__file__).resolve().parents[1]

class ApplicationTests(unittest.TestCase):
    def test_core_starts_without_regional_application(self):
        env = dict(os.environ)
        env.pop('HYMOSIM_APPLICATION', None)
        code = ('from spec import cases; from webserver.server import STANDARD_DAY; '
                'assert cases.DEFAULT_CASE == "station_demo"; assert STANDARD_DAY is None; '
                'import sys; assert "burgwaldhydro" not in sys.modules')
        subprocess.run([sys.executable, '-B', '-c', code], cwd=ROOT, env=env, check=True)

    def test_another_application_changes_selection_without_source_edits(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'application.json'
            path.write_text(json.dumps({'schema_version':1,'id':'synthetic_other',
                'title':'Another synthetic catchment','default_case':'station_other',
                'forecast_cases':['station_other'],'bbox_wgs84':[1,2,3,4]}))
            env = {**os.environ,'HYMOSIM_APPLICATION':str(path)}
            code = ('from spec import cases; from webserver.server import STANDARD_DAY; '
                    'assert cases.DEFAULT_CASE == "station_other"; assert STANDARD_DAY is None')
            subprocess.run([sys.executable,'-B','-c',code],cwd=ROOT,env=env,check=True)

    def test_provider_settings_and_invalid_extent_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'application.json'
            base={'schema_version':1,'id':'synthetic','title':'Synthetic',
                  'default_case':'station_demo','forecast_cases':[]}
            for change in ({'provider_profile':'forbidden'}, {'bbox_wgs84':[3,2,1,4]}):
                path.write_text(json.dumps(base|change))
                with self.assertRaises(ValueError):load(path)

if __name__ == '__main__':
    unittest.main()
