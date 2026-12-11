#!/usr/bin/env python3
"""Checks for the Mikrotik ingest and stage derivation.

    python3 analysis/data_acquisition/monitoring_network/test_monitoring_network.py
"""

import csv
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mikrotik  # noqa: E402
import derive_stage  # noqa: E402

DDS = ('received_at,device_id,f_port,rssi,snr,payload_json\n'
       '2025-09-18 00:05:12.532705367+00:00,dds75-lb-09,2,-47,9.25,"{""Bat"": 3.332, ""Distance_mm"": 708, ""Node_type"": ""DDS75-LB"", ""Sensor_flag"": 1, ""TempC_DS18B20"": 12.5}"\n'
       '2025-09-18 00:05:12.532705367+00:00,dds75-lb-09,2,-47,9.25,"{""Bat"": 3.332, ""Distance_mm"": 708, ""Node_type"": ""DDS75-LB"", ""Sensor_flag"": 1, ""TempC_DS18B20"": 12.5}"\n'
       '2025-09-18 02:25:12.1+02:00,dds75-lb-09,2,-47,9.0,"{""Bat"": 3.33, ""Distance_mm"": 0, ""Node_type"": ""DDS75-LB"", ""Sensor_flag"": 1}"\n')
PS = ('received_at,device_id,f_port,rssi,snr,payload_json\n'
      '2025-09-18 00:13:25.001415074+00:00,ps-lb-08,2,-45,9.25,"{""Bat_V"": 3.618, ""IDC_intput_mA"": 5.679, ""Node_type"": ""PS-LB"", ""Water_deep_cm"": 12.5}"\n'
      '2025-09-18 00:33:24.771580564+00:00,ps-lb-08,2,-45,11.0,"{""Bat_V"": 3.618, ""IDC_intput_mA"": 3.1, ""Node_type"": ""PS-LB"", ""Water_deep_cm"": 0}"\n')


class MonitoringNetworkTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.src, self.root = base / "mikrotik", base / "data"
        (self.src / "data").mkdir(parents=True)
        (self.src / "scripts").mkdir()
        (self.src / "scripts" / "devices.csv").write_text("#device_id,interval_min,ext_power\ndds75-lb-09,60,0\nps-lb-08,10,0\n")
        (self.src / "data" / "dds75-lb-09.csv").write_text(DDS)
        (self.src / "data" / "ps-lb-08.csv").write_text(PS)
        os.environ["BURGWALDHYDRO_DATA"] = str(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_ingest_normalises_and_flags(self):
        cov = {c["device_id"]: c for c in mikrotik.ingest(str(self.src), self.root)}
        self.assertEqual(cov["dds75-lb-09"]["uplinks"], 2)          # duplicate removed
        self.assertEqual(cov["dds75-lb-09"]["primary_flagged"], 1)  # zero distance
        obs = list(csv.DictReader(open(self.root / "observations/mikrotik/dds75-lb-09.csv")))
        dist = [o for o in obs if o["variable"] == "distance"]
        self.assertEqual([o["time_utc"] for o in dist], ["2025-09-18T00:05:12Z", "2025-09-18T00:25:12Z"])
        self.assertEqual((dist[0]["value"], dist[0]["unit"], dist[1]["qc"]), ("0.708", "m", "no_echo"))
        ps = list(csv.DictReader(open(self.root / "observations/mikrotik/ps-lb-08.csv")))
        depth = [o for o in ps if o["variable"] == "water_depth"]
        self.assertEqual([o["qc"] for o in depth], ["ok", "loop_below_4mA"])
        self.assertTrue((self.root / "raw/mikrotik-burgwald/uplinks/sources.csv").exists())

    def test_stage_needs_device_and_geometry(self):
        mikrotik.ingest(str(self.src), self.root)
        from station_management.registry import Registry
        database = self.root / "private/stations.sqlite3"
        Registry.initialise(database)
        with Registry(database) as registry:
            for site, family, source_id in (("101", "DDS75-LB", "dds75-lb-09"), ("102", "PS-LB", "ps-lb-08")):
                registry.add_site(site, "Synthetic site " + site, record_status="confirmed", source="Synthetic survey")
                registry.add_device(source_id, "Synthetic hardware", kind="sensor", record_status="confirmed", source="Synthetic label")
                registry.add_stream(source_id, source_id, "mikrotik", source_id, family, "Synthetic source evidence")
                registry.deploy(site, source_id, site, "2025-01-01T00:00:00Z", recorded_by="Synthetic operator")
                registry.save_assignment(site, site, family, stream_id=source_id, deployment_id=site,
                                         reference_height_m=1 if site == "101" else None, valid_from_utc="2025-01-01T00:00:00Z",
                                         source="Synthetic reference geometry", record_status="confirmed")
            registry.add_site("103", "Synthetic planned site")
            registry.save_assignment("103", "103", "HOBO")
        path = derive_stage.init(self.root)
        self.assertNotEqual(path, self.root / "static/monitoring_network/sensor_assignment.csv")
        rep = {r["site_id"]: r for r in derive_stage.derive(self.root)}
        self.assertEqual((rep["101"]["status"], rep["101"]["values"]), ("derived", 1))
        self.assertEqual(rep["102"]["status"], "no_reference_geometry")
        self.assertEqual(rep["103"]["status"], "unverified_assignment")
        stage = list(csv.DictReader(open(self.root / "derived/stage/101.csv")))
        self.assertEqual(stage[0]["stage_m"], "0.2920")


if __name__ == "__main__":
    unittest.main()
