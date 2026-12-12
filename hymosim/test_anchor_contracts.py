"""Independent context and meteorological handoff checks using synthetic inputs."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from netCDF4 import Dataset

from hymosim import application
from analysis.data_acquisition.precipitation import shared_weather
from analysis.run_control import operational


class ApplicationContractTests(unittest.TestCase):
    def definition(self, root, **extra):
        path = root / 'application.json'
        value = {'schema_version': 1, 'id': 'synthetic', 'title': 'Synthetic application',
                 'default_case': 'station_other', 'forecast_cases': [], **extra}
        path.write_text(json.dumps(value))
        return path

    def test_explicit_context_resolves_its_own_reference_and_manual(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {'HYMOSIM_APPLICATION': ''}):
            root = Path(folder)
            path = self.definition(root, standard_day='recipe.json', manual_directory='manual', manual_pdf_basename='synthetic-guide')
            (root / 'recipe.json').write_text(json.dumps({'event': {'start': '2024-01-01T04:25', 'end': '2024-01-01T10:25'}}))
            self.assertEqual(application.reference_day(path)['event']['start'], '2024-01-01T04:25')
            start, end = application.reference_event(path=path)
            self.assertEqual(start, datetime(2024, 1, 1, 4, 25, tzinfo=timezone.utc))
            self.assertEqual(end - start, timedelta(hours=6))
            self.assertEqual(application.manual_pdf('en', path), root / 'manual/synthetic-guide.en.pdf')

    def test_new_applications_use_explicit_reference_bounds_and_normalize_utc(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self.definition(Path(folder), reference_event={'start': '2024-01-01T05:00+01:00', 'end': '2024-01-01T06:00+01:00'})
            start, end = application.reference_event(path=path)
            self.assertEqual(start.hour, 4)
            self.assertEqual(end - start, timedelta(hours=1))
            self.assertEqual(application.reference_event('2025-01-01T00:00Z', '2025-01-01T01:00Z', path=path)[0].year, 2025)

    def test_no_hidden_regional_event_or_preparation_side_effect(self):
        from analysis.run_control.prepare_case import prepare_case
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {'HYMOSIM_APPLICATION': ''}):
            with self.assertRaisesRegex(ValueError, 'reference event'):
                application.reference_event()
            with patch('spec.cases.may_prepare'), self.assertRaisesRegex(ValueError, 'reference event'):
                prepare_case(Path(folder), 'other')
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_invalid_or_escaping_resources_and_times_are_rejected(self):
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as outside:
            root = Path(folder)
            for value in ('../outside.json', str(Path(outside) / 'recipe.json')):
                with self.subTest(value=value), self.assertRaises(ValueError):
                    application.load(self.definition(root, standard_day=value))
            (root / 'escape').symlink_to(outside, target_is_directory=True)
            with self.assertRaises(ValueError):
                application.load(self.definition(root, manual_directory='escape'))
            for event in ({'start': '2024-01-01T00:00', 'end': '2024-01-01T01:00'},
                          {'start': '2024-01-01T00:01Z', 'end': '2024-01-01T01:00Z'},
                          {'start': '2024-01-01T01:00Z', 'end': '2024-01-01T00:00Z'}):
                with self.subTest(event=event), self.assertRaises(ValueError):
                    application.load(self.definition(root, reference_event=event))

    def test_analysis_entry_points_use_the_shared_data_root(self):
        modules = ('analysis.model_core.build_domain',
                   'analysis.data_acquisition.precipitation.event_fields',
                   'analysis.data_acquisition.geodata.structures',
                   'analysis.modelling.dynamic.itzi.run_pilot')
        with tempfile.TemporaryDirectory() as folder:
            base = {k: v for k, v in os.environ.items()
                    if not k.startswith(('HYMOSIM_', 'BURGWALDHYDRO_'))}
            code = ('import importlib,sys; from pathlib import Path; '
                    'from hymosim.application import data_root; '
                    'assert data_root()==Path(sys.argv[1]); '
                    'assert all(importlib.import_module(n).DATA==data_root() for n in sys.argv[2:])')
            for change, expected in (({}, str(Path.home()/'.local/share/hymosim/data')),
                                     ({'BURGWALDHYDRO_DATA': folder+'/legacy'}, folder+'/legacy'),
                                     ({'BURGWALDHYDRO_DATA': folder+'/legacy', 'HYMOSIM_DATA': folder+'/chosen'}, folder+'/chosen')):
                with self.subTest(environment=change):
                    subprocess.run([sys.executable, '-B', '-c', code, expected, *modules],
                                   env=base|change, check=True)

    def test_forecast_policy_accepts_other_valid_time_zones(self):
        config = {'schema_version': 1, 'enabled': True, 'horizon_hours': 48, 'poll_minutes': 60,
                  'cases': ['station_other'], 'run_policy': {**operational.DEFAULT_POLICY, 'timezone': 'Pacific/Auckland'}}
        self.assertEqual(operational.validate_configuration(config)['run_policy']['timezone'], 'Pacific/Auckland')
        self.assertTrue(operational.daily_due(config['run_policy'], {}, datetime(2026, 1, 1, 14, tzinfo=timezone.utc)))
        with self.assertRaisesRegex(ValueError, 'time zone'):
            operational.validate_configuration({**config, 'run_policy': {**config['run_policy'], 'timezone': 'Not/A_Timezone'}})
        with self.assertRaises(ValueError):
            operational.validate_configuration({**config, 'run_policy': []})


class BundleContractTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        times = np.array([(start + timedelta(minutes=lead)).timestamp() for lead in shared_weather.FORECAST_LEADS])
        with Dataset(self.root / 'grid.nc', 'w') as grid:
            grid.uuidOfHGrid = 'synthetic'
            grid.createDimension('cell', 1)
            grid.createVariable('cell_index', 'i8', ('cell',))[:] = [7]
        with Dataset(self.root / 'data.nc', 'w') as data:
            data.uuidOfHGrid = 'synthetic'; data.forecast_reference_time_utc = start.isoformat()
            for name, length in (('cell', 1), ('step', 193), ('interval', 192), ('bound', 2)):
                data.createDimension(name, length)
            data.createVariable('cell_index', 'i8', ('cell',))[:] = [7]
            data.createVariable('step', 'i4', ('step',))[:] = shared_weather.FORECAST_LEADS
            for name, dims, values in (('valid_time', ('step',), times), ('interval_time_bounds', ('interval', 'bound'), np.column_stack((times[:-1], times[1:])))):
                var = data.createVariable(name, 'f8', dims); var[:] = values
                var.units = 'seconds since 1970-01-01 00:00:00 UTC'
            var = data.createVariable('TOT_PREC', 'f8', ('step', 'cell')); var[:] = (5 + np.arange(193))[:, None]
            var.units = 'mm'; var.kind = 'accum_since_start'
            var = data.createVariable('precipitation_depth', 'f8', ('interval', 'cell')); var[:] = 1; var.units = 'mm'
        self.manifest = {'schema_version': 1, 'product': shared_weather.FORECAST_PRODUCT,
            'forecast_reference_time_utc': start.isoformat(), 'field': 'TOT_PREC', 'field_kind': 'accum_since_start',
            'units': 'mm', 'grid': {'uuid': 'synthetic'},
            'completeness': {'state': 'complete', 'required_leads': 193, 'verified_leads': 193, 'step_minutes': 15, 'horizon_hours': 48},
            'samples': [{'lead_minutes': lead, 'valid_time_utc': (start + timedelta(minutes=lead)).isoformat(),
                         'provenance': {'run': start.isoformat(), 'step_minutes': lead}} for lead in shared_weather.FORECAST_LEADS]}
        self.refresh()

    def refresh(self):
        self.manifest['files'] = {role: {'path': role + '.nc', 'bytes': (self.root / (role + '.nc')).stat().st_size,
                                       'sha256': hashlib.sha256((self.root / (role + '.nc')).read_bytes()).hexdigest()} for role in ('data', 'grid')}
        (self.root / 'manifest.json').write_text(json.dumps(self.manifest))

    def values(self, values):
        with Dataset(self.root / 'data.nc', 'r+') as data:
            data['TOT_PREC'][:] = values[:, None]
            data['precipitation_depth'][:] = np.maximum(np.diff(values), 0)[:, None]
        self.refresh()

    def test_valid_offset_cumulative_forecast_is_preserved(self):
        self.assertEqual(shared_weather.read_forecast_bundle(self.root)['units'], 'mm')

    def test_unknown_units_are_rejected_even_when_hashes_and_labels_agree(self):
        with Dataset(self.root / 'data.nc', 'r+') as data:
            data['TOT_PREC'].units = 'm'
        self.manifest['units'] = 'm'; self.refresh()
        with self.assertRaises(ValueError):
            shared_weather.read_forecast_bundle(self.root)

    def test_negative_cumulative_and_large_drop_are_rejected(self):
        for values in (np.arange(193) - 1., np.r_[5., 6., 1., np.arange(190) + 8.]):
            with self.subTest(first=values[:3].tolist()):
                self.values(values)
                with self.assertRaisesRegex(ValueError, 'negative|decreases'):
                    shared_weather.read_forecast_bundle(self.root)

    def test_small_packing_drop_requires_explicit_finite_tolerance(self):
        values = 5. + np.arange(193); values[2] = 6. - 1e-5
        self.values(values)
        with self.assertRaises(ValueError):
            shared_weather.read_forecast_bundle(self.root)
        for sample in self.manifest['samples']:
            sample['provenance']['grib'] = {'packingError': 1e-4}
        self.refresh()
        shared_weather.read_forecast_bundle(self.root)
        self.manifest['samples'][0]['provenance']['grib']['packingError'] = -1
        self.refresh()
        with self.assertRaisesRegex(ValueError, 'packing'):
            shared_weather.read_forecast_bundle(self.root)

    def test_malformed_payload_records_fail_cleanly(self):
        original = dict(self.manifest)
        for change in ({'files': []}, {'files': {'data': {'path': '../outside', 'bytes': 1, 'sha256': 'x' * 64}}}, {'schema_version': True}):
            (self.root / 'manifest.json').write_text(json.dumps(original | change))
            with self.subTest(change=change), self.assertRaises(ValueError):
                shared_weather.read_bundle(self.root, shared_weather.FORECAST_PRODUCT)

    def test_unconfigured_consumer_has_no_provider_fallback(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(shared_weather.subprocess, 'run') as execute:
            with self.assertRaisesRegex(ValueError, 'METEODOCK_ARCHIVE'):
                shared_weather.catalogue()
            execute.assert_not_called()


if __name__ == '__main__':
    unittest.main()


class ReleaseWeatherBoundaryTests(unittest.TestCase):
    def test_unconfigured_acquisition_and_malformed_requests_do_not_queue(self):
        from spec.task_protocol import submit_task
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {'METEODOCK_ARCHIVE':'', 'BURGWALDHYDRO_METEO_ARCHIVE':''}), patch('spec.task_protocol.cases.runnable'):
            queue = Path(folder)/'tasks'
            base = {'case':'station_other','start':'2020-01-01T00:00Z','end':'2020-01-01T00:05Z'}
            for source, method in (('stations','nearest'),('radar','nearest'),('icon_archive','triangle'),('icon_openmeteo','triangle')):
                with self.subTest(source=source), self.assertRaisesRegex(ValueError, 'MeteoDock'):
                    submit_task(queue, {'task':'build_event','params':base|{'source':source,'method':method}})
            with self.assertRaisesRegex(ValueError, 'MeteoDock'):
                submit_task(queue, {'task':'build_event','params':base|{'source':'icon_archive','method':'triangle','fetch':False}})
            for params in ([], {'source':'radar'}, {'source':'radar','method':'nearest'}):
                with self.subTest(params=params), self.assertRaises(ValueError):
                    submit_task(queue, {'task':'build_event','params':params})
            with self.assertRaisesRegex(ValueError, 'MeteoDock'):
                submit_task(queue, {'task':'sync_icon_archive'})
            self.assertFalse(queue.exists())
            item = submit_task(queue, {'task':'build_event','params':base|{'source':'icon_openmeteo','method':'triangle','fetch':False}})
            self.assertEqual(len(item['commands']), 1)
            self.assertNotIn('Rscript', item['commands'][0])

    def test_icon_reader_rejects_direct_archive_access(self):
        from analysis.data_acquisition.precipitation.icon_fields import archive_series
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(ValueError, 'MeteoDock bundles'):
                archive_series(Path(folder), np.array([9.]), np.array([51.]), None, None)
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_adapter_large_json_output_does_not_deadlock_progress_pipe(self):
        with tempfile.TemporaryDirectory() as folder:
            cli = Path(folder)/'adapter'
            cli.write_text('#!'+sys.executable+'\nimport sys,json\nsys.stderr.write("progress\\n");sys.stderr.flush()\nprint(json.dumps({"payload":"x"*200000}))\n')
            cli.chmod(0o700)
            env = dict(os.environ, METEODOCK_ARCHIVE=folder, METEODOCK_CLI=str(cli))
            code = 'from analysis.data_acquisition.precipitation.shared_weather import _command; print(len(_command("ensure-observations")["payload"]))'
            result = subprocess.run([sys.executable,'-B','-c',code],env=env,capture_output=True,text=True,timeout=10,check=True)
            self.assertEqual(result.stdout.strip(),'200000')
            self.assertIn('progress',result.stderr)
