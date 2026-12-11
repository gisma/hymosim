"""Offline checks for geodata/structures.py (no network, no GDAL).

    python3 -m unittest analysis.data_acquisition.geodata.test_structures
"""

import unittest

from analysis.data_acquisition.geodata import structures as st

CAPS = b"""<?xml version="1.0"?>
<wfs:WFS_Capabilities xmlns:wfs="http://www.opengis.net/wfs/2.0" version="2.0.0">
 <wfs:FeatureTypeList>
  <wfs:FeatureType><wfs:Name>adv:AX_BauwerkImGewaesserbereich</wfs:Name></wfs:FeatureType>
  <wfs:FeatureType><wfs:Name>adv:AX_DammWallDeich</wfs:Name></wfs:FeatureType>
 </wfs:FeatureTypeList>
</wfs:WFS_Capabilities>"""


class StructuresTest(unittest.TestCase):
    def test_capabilities_and_hits(self):
        self.assertEqual(st.capability_types(CAPS), {"adv:AX_BauwerkImGewaesserbereich", "adv:AX_DammWallDeich"})
        hits = b'<wfs:FeatureCollection xmlns:wfs="http://www.opengis.net/wfs/2.0" numberMatched="4321" numberReturned="0"/>'
        self.assertEqual(st.number_matched(hits), 4321)
        with self.assertRaises(ValueError):
            st.number_matched(b'<wfs:FeatureCollection xmlns:wfs="http://www.opengis.net/wfs/2.0" numberMatched="unknown"/>')

    def test_wfs_url_has_no_scientific_notation(self):
        url = st.wfs_url("https://example/wfs", REQUEST="GetFeature", BBOX="478881,5633144,500000,5655428," + st.CRS)
        self.assertIn("500000", url)
        self.assertNotIn("e%2B05", url)

    def test_utm_bbox_contains_corners(self):
        # 9.0 deg E is the UTM 32 central meridian (x = 500000); the envelope equals the one the
        # ALKIS land-use retrieval recorded in static/land_use/alkis_land_use_sources.csv
        self.assertEqual(st.utm_bbox((8.70, 50.85, 9.00, 51.05)), (478881, 5633144, 500000, 5655428))

    def test_overpass_query_and_kinds(self):
        q = st.overpass_query((8.70, 50.85, 9.00, 51.05))
        self.assertIn("way[\"tunnel\"=\"culvert\"](50.85,8.7,51.05,9.0);", q)
        self.assertEqual(st.osm_kind({"waterway": "stream", "tunnel": "culvert"}), "culvert")
        self.assertEqual(st.osm_kind({"highway": "track", "bridge": "yes"}), "bridge")
        self.assertEqual(st.osm_kind({"highway": "primary", "embankment": "yes"}), "embankment")
        self.assertEqual(st.osm_kind({"waterway": "stream", "tunnel": "yes"}), "covered_watercourse")

    def test_osm_to_geojson(self):
        response = {"elements": [
            {"type": "way", "id": 1, "tags": {"waterway": "stream", "tunnel": "culvert", "width": "0.8 m"},
             "geometry": [{"lon": 8.8, "lat": 50.9}, {"lon": 8.81, "lat": 50.9}]},
            {"type": "node", "id": 2, "lon": 8.9, "lat": 50.95, "tags": {"waterway": "weir"}}]}
        fc = st.osm_to_geojson(response)
        self.assertEqual([f["properties"]["kind"] for f in fc["features"]], ["culvert", "weir"])
        self.assertEqual(fc["features"][0]["properties"]["width"], "0.8 m")
        with self.assertRaises(ValueError):
            st.osm_to_geojson({"remark": "runtime error: timeout", "elements": []})
        with self.assertRaises(ValueError):
            st.osm_to_geojson({"elements": [response["elements"][1], response["elements"][1]]})

    def test_gml_pages_to_geojson(self):
        import tempfile
        from pathlib import Path
        gml = b"""<?xml version="1.0" encoding="utf-8"?>
<wfs:FeatureCollection numberReturned="3" numberMatched="unknown" xmlns="http://www.adv-online.de/namespaces/adv/gid/7.1"
 xmlns:gml="http://www.opengis.net/gml/3.2" xmlns:wfs="http://www.opengis.net/wfs/2.0" xmlns:xlink="http://www.w3.org/1999/xlink">
<wfs:boundedBy><gml:Envelope><gml:lowerCorner>0 0</gml:lowerCorner><gml:upperCorner>1 1</gml:upperCorner></gml:Envelope></wfs:boundedBy>
<wfs:member><AX_BauwerkImGewaesserbereich gml:id="A1">
 <anlass xlink:href="x/2000" xlink:title="Spitzenaktualisierung"/>
 <position><gml:LineString gml:id="g1"><gml:posList>490902.36 5639522.89 490905.65 5639524.76</gml:posList></gml:LineString></position>
 <bauwerksfunktion>2010</bauwerksfunktion></AX_BauwerkImGewaesserbereich></wfs:member>
<wfs:member><AX_BauwerkImGewaesserbereich gml:id="A2">
 <position><gml:Point gml:id="g2"><gml:pos>490000 5640000</gml:pos></gml:Point></position>
 <bauwerksfunktion>2120</bauwerksfunktion><name>Niederwetter</name><bezeichnung>25811255</bezeichnung></AX_BauwerkImGewaesserbereich></wfs:member>
<wfs:member><AX_BauwerkImGewaesserbereich gml:id="A3">
 <position><gml:Polygon gml:id="g3"><gml:exterior><gml:LinearRing><gml:posList>0 0 1 0 1 1 0 0</gml:posList></gml:LinearRing></gml:exterior></gml:Polygon></position>
 <bauwerksfunktion>2020</bauwerksfunktion></AX_BauwerkImGewaesserbereich></wfs:member>
</wfs:FeatureCollection>"""
        with tempfile.TemporaryDirectory() as d:
            page = Path(d) / "page.gml"
            page.write_bytes(gml)
            fc = st.gml_pages_to_geojson([page])
            with self.assertRaises(ValueError):
                st.gml_pages_to_geojson([page, page])          # duplicate objects across pages
        types = [f["geometry"]["type"] for f in fc["features"]]
        self.assertEqual(types, ["LineString", "Point", "Polygon"])
        p = [f["properties"] for f in fc["features"]]
        self.assertEqual([x["bauwerksfunktion_name"] for x in p], ["Durchlass", "Pegel", "Rückhaltebecken"])
        self.assertEqual(p[0]["anlass"], "Spitzenaktualisierung")
        self.assertEqual(p[1]["bezeichnung"], "25811255")
        self.assertEqual(fc["features"][0]["geometry"]["coordinates"][1], [490905.65, 5639524.76])

    def test_exception_report_is_not_cached(self):
        import tempfile, unittest.mock
        from pathlib import Path
        body = (b'<?xml version="1.0"?><ExceptionReport xmlns="http://www.opengis.net/ows/1.1"><Exception>'
                b'<ExceptionText>FeatureType "adv:AX_BoeschungKliff" has no geometry property</ExceptionText>'
                b'</Exception></ExceptionReport>')

        class Response:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return body

        with tempfile.TemporaryDirectory() as d, unittest.mock.patch("urllib.request.urlopen", return_value=Response()):
            path = Path(d) / "hits.xml"
            with self.assertRaises(st.WFSException) as ctx:
                st.fetch("https://example/wfs", path)
            self.assertFalse(path.exists())
        self.assertIn("no geometry property", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
