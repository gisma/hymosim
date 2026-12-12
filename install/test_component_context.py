"""An installed application must survive setup, service launch and a different shell."""
import argparse
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from install import manage
from webserver.monitoring import pipeline


class ComponentContextTests(unittest.TestCase):
    def test_setup_records_application_and_runtime_restores_it(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            definition=root/"application.json"
            definition.write_text(json.dumps({"schema_version":1,"id":"another_region","title":"Another Region",
                                               "default_case":"station_other","forecast_cases":[]}))
            args=argparse.Namespace(data=root/"data",state_home=root/"state",port=8765,profile="workspace",
                                   itzi_env=root/"solver",public_origin=None,application=definition)
            config=manage.configuration(args)
            self.assertEqual(config["application"],str(definition))
            with patch.dict("os.environ",{"HYMOSIM_APPLICATION":"/unrelated/shell/context"},clear=True):
                env=manage.runtime_environment(config)
            self.assertEqual(env["HYMOSIM_APPLICATION"],str(definition))
            self.assertEqual(config["service_prefix"],"another_region")
            self.assertTrue(all(p.name.startswith("another_region-") for p in manage.unit_files(config,root/"config.json")))

    def test_generic_instance_does_not_inherit_a_region(self):
        with tempfile.TemporaryDirectory() as folder:
            config={"data":folder+"/data","state_home":folder+"/state"}
            with patch.dict("os.environ",{"HYMOSIM_APPLICATION":"/unrelated/region"},clear=True):
                self.assertNotIn("HYMOSIM_APPLICATION",manage.runtime_environment(config))

    def test_pipeline_supports_canonical_and_legacy_weather_connections(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            for key in ("METEODOCK_ARCHIVE","BURGWALDHYDRO_METEO_ARCHIVE"):
                with self.subTest(key=key),patch.dict("os.environ",{key:folder},clear=True):
                    result=pipeline(root)
                    self.assertIn(folder,json.dumps(result))

    def test_runtime_secrets_follow_the_configured_state_home(self):
        from station_management.storage import native_root
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            config={"data":str(root/"data"),"state_home":str(root/"chosen-state")}
            source=native_root(config["data"],config["state_home"])/"secrets/runtime.env"
            source.parent.mkdir(parents=True,mode=0o700)
            source.write_text("METEODOCK_ARCHIVE=/synthetic/weather-archive\n")
            source.chmod(0o600)
            with patch.dict("os.environ",{"XDG_STATE_HOME":str(root/"unrelated-state")},clear=True):
                self.assertEqual(manage.runtime_environment(config)["METEODOCK_ARCHIVE"],"/synthetic/weather-archive")

    def test_scientific_preflight_detects_missing_radar_projection_runtime(self):
        def available(command, **kwargs):
            return not any("pyproj" in str(argument) for argument in command)
        config = {"python": "/synthetic/worker-python", "profile": "full", "itzi_env": "/synthetic/solver"}
        with patch.object(manage, "probe", side_effect=available), patch.object(manage, "grass_version", return_value=True):
            checks = manage.dependencies(config)
        self.assertFalse(checks["Worker Python: GDAL/NumPy raster I/O, SciPy, NetCDF4, PyProj"])
        self.assertFalse(checks["GIS Python: GDAL/NumPy raster I/O, SciPy, NetCDF4, PyProj"])
        self.assertTrue(all(value for name, value in checks.items() if not name.startswith(("Worker Python:", "GIS Python:"))))

    def test_scientific_preflight_requires_worker_gdal_array_support(self):
        config = {"python": "/synthetic/worker-python", "profile": "full", "itzi_env": "/synthetic/solver"}
        def available(command, **kwargs):
            return not (command[0] == config["python"] and "ReadAsArray" in command[-1])
        with patch.object(manage, "probe", side_effect=available), patch.object(manage, "grass_version", return_value=True):
            checks = manage.dependencies(config)
        self.assertFalse(checks["Worker Python: GDAL/NumPy raster I/O, SciPy, NetCDF4, PyProj"])
        self.assertTrue(checks["GIS Python: GDAL/NumPy raster I/O, SciPy, NetCDF4, PyProj"])
