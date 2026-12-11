"""Adapter-only forecast consumption; provider acquisition is never mocked in."""

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from netCDF4 import Dataset

from analysis.data_acquisition.precipitation import forecast_bundle, shared_weather


class ForecastBundleTests(unittest.TestCase):
    def test_only_complete_adapter_run_is_exported_once(self):
        reference="2026-01-01T00:00:00+00:00"
        def exported(path,run):
            path.mkdir();(path/"manifest.json").write_text("{}")
        with tempfile.TemporaryDirectory() as temporary, \
             patch.object(shared_weather,"configured",return_value=True), \
             patch.object(shared_weather,"forecast_status",return_value={"state":"ready","latest_complete_run_utc":reference}), \
             patch.object(shared_weather,"forecast_bundle",side_effect=exported) as export, \
             patch.object(shared_weather,"read_forecast_bundle") as validate:
            first=forecast_bundle.synchronize(temporary)
            self.assertEqual(first,forecast_bundle.synchronize(temporary))
            self.assertEqual(export.call_count,1)
            self.assertEqual(validate.call_count,2)
            self.assertEqual(export.call_args.args[1],reference)

    def test_missing_adapter_input_has_no_fallback(self):
        with tempfile.TemporaryDirectory() as temporary, \
             patch.object(shared_weather,"configured",return_value=True), \
             patch.object(shared_weather,"forecast_status",return_value={"state":"missing"}), \
             patch.object(shared_weather,"forecast_bundle") as export:
            with self.assertRaises(ValueError):forecast_bundle.synchronize(temporary)
            export.assert_not_called()

    def test_adapter_intervals_conserve_depth_without_assuming_zero_start(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder=Path(temporary);start=datetime(2026,1,1,tzinfo=timezone.utc)
            times=np.array([(start+timedelta(minutes=lead)).timestamp() for lead in shared_weather.FORECAST_LEADS])
            with Dataset(folder/"grid.nc","w") as grid:
                grid.uuidOfHGrid="synthetic"
                grid.createDimension("cell",1);grid.createDimension("nv",3)
                grid.createVariable("cell_index","i8",("cell",))[:]=[7]
                grid.createVariable("vlon","f8",("cell","nv"))[:]=[[8,9,8]]
                grid.createVariable("vlat","f8",("cell","nv"))[:]=[[50,50,51]]
            with Dataset(folder/"data.nc","w") as data:
                data.uuidOfHGrid="synthetic";data.forecast_reference_time_utc=start.isoformat()
                for name,length in (("cell",1),("step",193),("interval",192),("bound",2)):data.createDimension(name,length)
                data.createVariable("cell_index","i8",("cell",))[:]=[7]
                data.createVariable("step","i4",("step",))[:]=shared_weather.FORECAST_LEADS
                for name,dims,values in (("valid_time",("step",),times),("interval_time_bounds",("interval","bound"),np.column_stack((times[:-1],times[1:])))):
                    var=data.createVariable(name,"f8",dims);var[:]=values;var.units="seconds since 1970-01-01 00:00:00 UTC"
                var=data.createVariable("TOT_PREC","f8",("step","cell"));var[:]=(5+np.arange(193))[:,None];var.units="mm";var.kind="accum_since_start"
                var=data.createVariable("precipitation_depth","f8",("interval","cell"));var[:]=1;var.units="mm"
            manifest={"schema_version":1,"product":shared_weather.FORECAST_PRODUCT,"forecast_reference_time_utc":start.isoformat(),
                      "field":"TOT_PREC","field_kind":"accum_since_start","units":"mm","grid":{"uuid":"synthetic"},
                      "completeness":{"state":"complete","required_leads":193,"verified_leads":193,"step_minutes":15,"horizon_hours":48},
                      "samples":[{"lead_minutes":lead,"valid_time_utc":(start+timedelta(minutes=lead)).isoformat(),
                                  "provenance":{"run":start.isoformat(),"step_minutes":lead}} for lead in shared_weather.FORECAST_LEADS],
                      "files":{role:{"path":role+".nc","bytes":(folder/(role+".nc")).stat().st_size,
                                      "sha256":hashlib.sha256((folder/(role+".nc")).read_bytes()).hexdigest()} for role in ("data","grid")}}
            (folder/"manifest.json").write_text(json.dumps(manifest))
            rows=list(forecast_bundle.series(folder,np.array([8.2]),np.array([50.2])))
            self.assertEqual(len(rows),576)
            self.assertAlmostEqual(sum(float(value[0]) for _,value in rows),192)
            self.assertEqual(rows[-1][0],start+timedelta(hours=48))
            (folder/"data.nc").write_bytes(b"corrupt")
            with self.assertRaises(ValueError):shared_weather.read_forecast_bundle(folder)
