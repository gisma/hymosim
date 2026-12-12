"""Retrieve hydraulic structures: bridges, culverts and piped watercourses, embankments, dams, weirs.

    python3 -m analysis.data_acquisition.geodata.structures retrieve
    python3 -m analysis.data_acquisition.geodata.structures retrieve --sources osm
    python3 -m analysis.data_acquisition.geodata.structures summary

Sources
    osm      OpenStreetMap via Overpass: ways and nodes tagged bridge, tunnel=culvert, waterway+tunnel,
             embankment=yes, man_made=embankment|dyke|dam|weir|culvert, waterway=dam|weir|sluice_gate.
             Licence ODbL 1.0, (c) OpenStreetMap contributors.
    atkis    HVBG WFS "HE Basis-DLM AAA-Modell-basiert" (simple-feature schema), open data.
    alkis    HVBG WFS "HE ALKIS AAA-Modell-basiert" (simple-feature schema), open data.
             For both AAA services the object types below are requested if the service lists them:
             AX_BauwerkImGewaesserbereich (culverts, weirs, dams ...), AX_BauwerkImVerkehrsbereich
             (bridges ...), AX_DammWallDeich, AX_Gewaesserachse (watercourse axes, incl. piped
             sections), AX_Gelaendekante (terrain edges, embankment slopes).

Output below the data directory
    raw/structures/<source>/...            unchanged server responses (JSON, GML pages, capabilities)
    static/structures/osm_structures.geojson
    static/structures/<source>_<type>.geojson  EPSG:25832, all simple attributes, code names added
    static/structures/sources.csv          provider, type, URL, retrieval time, feature count, licence

Design: one Python runtime with the analysis worker; network and XML/JSON handling use the standard
library only (including the GML reader), so retrieval and conversion run and are testable without GDAL.
The terrain is not modified here; how each structure enters a hydraulic case is decided separately.
"""

import argparse
import csv
import json
import sqlite3
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
from hymosim.application import data_root

DATA = data_root()

# Public Overpass instances (OSM wiki "Overpass API", public instances), tried in this order.
OVERPASS = ("https://overpass-api.de/api/interpreter",
            "https://overpass.private.coffee/api/interpreter",
            "https://maps.mail.ru/osm/tools/overpass/api/interpreter")
AAA_SERVICES = {
    "atkis": ("https://www.gds.hessen.de/wfs2/aaa-suite/cgi-bin/atkis-bdlm/sf/wfs",
              "HVBG, ATKIS Basis-DLM (WFS HE Basis-DLM AAA-Modell-basiert)"),
    "alkis": ("https://www.gds.hessen.de/wfs2/aaa-suite/cgi-bin/alkis/sf/wfs",
              "HVBG, ALKIS (WFS HE ALKIS AAA-Modell-basiert)"),
}
AAA_LICENCE = "Datenlizenz Deutschland - Zero - Version 2.0 (HVBG open data)"
AAA_TYPES = ("adv:AX_BauwerkImGewaesserbereich", "adv:AX_BauwerkImVerkehrsbereich", "adv:AX_DammWallDeich",
             "adv:AX_Gewaesserachse", "adv:AX_Gelaendekante", "adv:AX_Boeschungsflaeche")
# AX_BoeschungKliff is listed by both services but has no geometry of its own (the server rejects a
# BBOX filter: "has no geometry property"); its geometry is carried by AX_Boeschungsflaeche and
# AX_Gelaendekante, which are requested instead.
# Control type: if every structure type returns 0 features, this one must not, or the query itself is wrong.
AAA_CONTROL = {"atkis": "adv:AX_Strassenachse", "alkis": "adv:AX_Gebaeude"}
# Code lists (AdV, Objektartenkatalog Basis-DLM, GeoInfoDok 7.1.2,
# https://sg.geodatenzentrum.de/web_public/gdz/dokumentation/deu/OK_Basis-DLM_712.pdf)
BAUWERKSFUNKTION = {
    "1800": "Brücke", "1801": "Mehrstöckige Brücke", "1802": "Bogenbrücke", "1803": "Fachwerkbrücke",
    "1804": "Hängebrücke", "1805": "Pontonbrücke", "1806": "Drehbrücke", "1807": "Hebebrücke",
    "1808": "Zugbrücke", "1820": "Steg", "1830": "Hochbahn, Hochstraße", "1870": "Tunnel, Unterführung",
    "1880": "Schutzgalerie, Einhausung", "1890": "Schleusenkammer", "1900": "Durchfahrt",
    "2010": "Durchlass", "2011": "Rohrdurchlass", "2012": "Düker", "2013": "Wassertunnel, Wasserstollen, Druckstollen",
    "2020": "Rückhaltebecken", "2030": "Staumauer", "2040": "Staudamm", "2050": "Wehr", "2060": "Sicherheitstor",
    "2070": "Siel", "2080": "Sperrwerk", "2085": "Verschlussbauwerk", "2090": "Schöpfwerk", "2110": "Fischtreppe",
    "2120": "Pegel", "2130": "Uferbefestigung"}
DAMM_ART = {"1910": "Hochwasserdeich", "1920": "Hauptdeich, Landesschutzdeich", "1930": "Überlaufdeich",
            "1940": "Leitdeich", "1950": "Polderdeich", "1960": "Schlafdeich", "1970": "Mitteldeich",
            "1980": "Binnendeich", "1990": "Wall", "2000": "Knick"}
DAMM_FUNKTION = {"3001": "Hochwasserschutz, Sturmflutschutz", "3002": "Verkehrsführung",
                 "3003": "Hochwasserschutz, Sturmflutschutz zugleich Verkehrsführung", "3004": "Lärmschutz"}
HYDROLOGISCHES_MERKMAL = {"2000": "Nicht ständig Wasser führend", "3000": "Trocken, versiegt"}
GEWAESSERBREITE = {"3": "> 0 bis <= 3 m", "6": "> 3 bis <= 6 m", "12": "> 6 bis <= 12 m"}
GML = "{http://www.opengis.net/gml/3.2}"
XLINK = "{http://www.w3.org/1999/xlink}"
OSM_TAGS = ("bridge", "tunnel", "layer", "embankment", "cutting", "man_made", "waterway", "highway", "railway",
            "width", "diameter", "height", "material", "name", "ref")
PAGE = 2000
WFS = "{http://www.opengis.net/wfs/2.0}"
CRS = "urn:ogc:def:crs:EPSG::25832"


# ---------------------------------------------------------------- extent
def acquisition_bbox(data):
    """(west, south, east, north) in degrees from static/acquisition_extent.gpkg (gpkg_contents)."""
    with sqlite3.connect(data / "static/acquisition_extent.gpkg") as con:
        row = con.execute("select min_x, min_y, max_x, max_y, srs_id from gpkg_contents").fetchone()
    if row is None or row[4] != 4326:
        raise ValueError("acquisition_extent.gpkg must describe its extent in EPSG:4326")
    return tuple(float(v) for v in row[:4])


def utm_bbox(bbox):
    """Envelope of the degree bbox in EPSG:25832, rounded outward to whole metres."""
    from analysis.data_acquisition.precipitation.event_fields import lonlat_to_utm32
    import numpy as np
    w, s, e, n = bbox
    lon = np.array([w, e, w, e, (w + e) / 2, (w + e) / 2])
    lat = np.array([s, s, n, n, s, n])
    x, y = lonlat_to_utm32(lon, lat)
    return (int(np.floor(x.min())), int(np.floor(y.min())), int(np.ceil(x.max())), int(np.ceil(y.max())))


# ---------------------------------------------------------------- http
class WFSException(ValueError):
    """The service answered with an OGC ExceptionReport."""


def fetch(url, path, retries=3, timeout=180, data=None):
    """Download url (POST if data is given) to path via .partial; reuse an existing non-empty file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file() and path.stat().st_size > 0:
        return path.read_bytes()
    error = None
    for attempt in range(retries):
        try:
            request = urllib.request.Request(url, data=data, headers={"User-Agent": "burgwaldhydro"})
            with urllib.request.urlopen(request, timeout=timeout) as r:
                body = r.read()
            if not body:
                raise IOError("empty response")
            if b"ExceptionReport" in body[:600]:
                text = ET.fromstring(body).itertext()
                raise WFSException(" ".join(" ".join(text).split()))
            tmp = path.with_name(path.name + ".partial")
            tmp.write_bytes(body)
            tmp.rename(path)
            return body
        except WFSException:
            raise                # a rejected request is not retried and never cached
        except Exception as e:   # noqa: BLE001 - network errors of any kind are retried, then reported
            error = e
            time.sleep(5 * (attempt + 1))
    raise IOError(f"Could not retrieve {url}: {error}")


# ---------------------------------------------------------------- OSM
def overpass_query(bbox):
    w, s, e, n = bbox
    b = f"({s},{w},{n},{e});"
    parts = ['way["bridge"]["bridge"!="no"]', 'way["tunnel"="culvert"]', 'way["waterway"]["tunnel"]',
             'way["embankment"="yes"]', 'way["man_made"~"^(embankment|dyke|dam|weir|culvert)$"]',
             'way["waterway"~"^(dam|weir)$"]', 'node["waterway"~"^(dam|weir|sluice_gate)$"]',
             'node["man_made"="culvert"]']
    return "[out:json][timeout:120];(" + "".join(p + b for p in parts) + ");out geom;"


def osm_kind(tags):
    g = lambda k: tags.get(k, "")   # noqa: E731
    if g("tunnel") == "culvert" or g("man_made") == "culvert":
        return "culvert"
    if g("waterway") and g("tunnel"):
        return "covered_watercourse"
    if g("bridge") and g("bridge") != "no":
        return "bridge"
    if g("waterway") in ("dam", "weir", "sluice_gate"):
        return g("waterway")
    if g("man_made") in ("dam", "weir", "dyke", "embankment"):
        return g("man_made")
    if g("embankment") == "yes":
        return "embankment"
    return "other"


def osm_to_geojson(response):
    if response.get("remark"):
        raise ValueError(f"Incomplete Overpass response: {response['remark']}")
    features, seen = [], set()
    for e in response.get("elements", []):
        key = (e["type"], e["id"])
        if key in seen:
            raise ValueError(f"Duplicate Overpass element {key}")
        seen.add(key)
        tags = e.get("tags", {})
        if e["type"] == "way":
            coords = [[p["lon"], p["lat"]] for p in e.get("geometry", [])]
            if len(coords) < 2:
                raise ValueError(f"Incomplete geometry for way {e['id']}")
            geometry = {"type": "LineString", "coordinates": coords}
        elif e["type"] == "node":
            geometry = {"type": "Point", "coordinates": [e["lon"], e["lat"]]}
        else:
            continue
        props = {"source_id": f"{e['type']}/{e['id']}", "kind": osm_kind(tags)}
        props.update({k: tags.get(k) for k in OSM_TAGS})
        features.append({"type": "Feature", "geometry": geometry, "properties": props})
    return {"type": "FeatureCollection", "features": features}


def retrieve_osm(data, bbox, out, raw, sources):
    query = overpass_query(bbox)
    payload = urllib.parse.urlencode({"data": query}).encode()
    errors = []
    for url in OVERPASS:
        try:
            body = fetch(url, raw / "osm" / "overpass_structures.json", retries=2, data=payload)
            response = json.loads(body)
            break
        except (IOError, ValueError) as e:   # gateway time-outs, rate limits, HTML error pages
            errors.append(str(e))
            bad = raw / "osm" / "overpass_structures.json"
            if bad.is_file():
                bad.unlink()
    else:
        raise IOError("All Overpass instances failed: " + " | ".join(errors))
    url = f"{url} (POST data={query})"
    fc = osm_to_geojson(response)
    (out / "osm_structures.geojson").write_text(json.dumps(fc), encoding="utf-8")
    kinds = {}
    for f in fc["features"]:
        kinds[f["properties"]["kind"]] = kinds.get(f["properties"]["kind"], 0) + 1
    sources.append({"source": "osm", "type": "structures", "provider": "OpenStreetMap via Overpass",
                    "url": url, "data_timestamp": response.get("osm3s", {}).get("timestamp_osm_base", ""),
                    "features": len(fc["features"]), "licence": "ODbL 1.0, (c) OpenStreetMap contributors",
                    "file": "osm_structures.geojson"})
    return kinds


# ---------------------------------------------------------------- AAA WFS (ATKIS / ALKIS)
def wfs_url(endpoint, **params):
    base = {"SERVICE": "WFS", "VERSION": "2.0.0"}
    base.update(params)
    return endpoint + "?" + urllib.parse.urlencode(base)


def capability_types(xml_bytes):
    root = ET.fromstring(xml_bytes)
    return {el.text.strip() for el in root.iter(WFS + "Name") if el.text and el.text.strip()}


def number_matched(xml_bytes):
    value = ET.fromstring(xml_bytes).attrib.get("numberMatched")
    if value is None or not value.isdigit():
        raise ValueError(f"The WFS did not report numberMatched ({value!r})")
    return int(value)


def retrieve_aaa(source, data, ubbox, out, raw, sources):
    endpoint, provider = AAA_SERVICES[source]
    folder = raw / source
    caps = fetch(wfs_url(endpoint, REQUEST="GetCapabilities"), folder / "capabilities.xml")
    available = capability_types(caps)
    bbox = ",".join(str(v) for v in ubbox) + "," + CRS
    result = {}
    for type_name in AAA_TYPES:
        if type_name not in available:
            result[type_name] = "not offered by the service"
            continue
        try:
            result[type_name] = _retrieve_type(source, data, endpoint, provider, type_name, bbox, folder, out, sources)
        except WFSException as e:
            result[type_name] = {"error": str(e)}
    if result and all(v == 0 or isinstance(v, (str, dict)) for v in result.values()):
        control = AAA_CONTROL[source]
        if control in available:
            hits = fetch(wfs_url(endpoint, REQUEST="GetFeature", TYPENAMES=control, SRSNAME=CRS, BBOX=bbox,
                                 RESULTTYPE="hits"), folder / "control_hits.xml")
            result["control " + control] = number_matched(hits)
    return result


def _retrieve_type(source, data, endpoint, provider, type_name, bbox, folder, out, sources):
    """Retrieve one AAA object type: hit count, GML pages, GeoJSON, provenance row. Returns the count."""
    short = type_name.split(":")[1]
    hits = fetch(wfs_url(endpoint, REQUEST="GetFeature", TYPENAMES=type_name, SRSNAME=CRS, BBOX=bbox,
                         RESULTTYPE="hits"), folder / short / "hits.xml")
    count = number_matched(hits)
    pages = []
    for start in range(0, count, PAGE):
        url = wfs_url(endpoint, REQUEST="GetFeature", TYPENAMES=type_name, SRSNAME=CRS, BBOX=bbox,
                      STARTINDEX=start, COUNT=PAGE)
        path = folder / short / f"page_{start:06d}.gml"
        fetch(url, path)
        returned = ET.fromstring(path.read_bytes()).attrib.get("numberReturned")
        if returned is not None and returned.isdigit() and start + int(returned) < min(count, start + PAGE):
            raise ValueError(f"{type_name}: page at {start} returned {returned} features")
        pages.append(path)
    target = out / f"{source}_{short}.geojson"
    if count:
        fc = gml_pages_to_geojson(pages)
        if len(fc["features"]) != count:
            raise ValueError(f"{type_name}: {len(fc['features'])} features read, the service reported {count}")
        target.write_text(json.dumps(fc, ensure_ascii=False), encoding="utf-8")
    elif target.exists():
        target.unlink()
    sources.append({"source": source, "type": type_name, "provider": provider,
                    "url": wfs_url(endpoint, REQUEST="GetFeature", TYPENAMES=type_name, SRSNAME=CRS, BBOX=bbox),
                    "data_timestamp": "", "features": count, "licence": AAA_LICENCE,
                    "file": target.name if count else ""})
    return count


def _coords(text, dim=2):
    v = [float(x) for x in text.split()]
    return [v[i:i + dim] for i in range(0, len(v), dim)]


def _rings(el):
    return [_coords(p.text) for p in el.iter(GML + "posList")] or [[c[0] for c in (_coords(p.text) for p in el.iter(GML + "pos"))]]


def gml_geometry(el):
    """GeoJSON geometry for the GML 3.2 simple-feature geometries used by the AAA services."""
    kind = el.tag.replace(GML, "")
    if kind == "Point":
        return {"type": "Point", "coordinates": _coords(el.find(GML + "pos").text)[0]}
    if kind in ("LineString", "Curve", "CompositeCurve", "OrientableCurve"):
        parts = [c for p in el.iter(GML + "posList") for c in _coords(p.text)]
        return {"type": "LineString", "coordinates": parts}
    if kind in ("Polygon", "Surface", "PolygonPatch"):
        ext = [r for r in el.iter(GML + "exterior")]
        ints = [r for r in el.iter(GML + "interior")]
        return {"type": "Polygon", "coordinates": [_rings(r)[0] for r in ext + ints]}
    if kind in ("MultiPoint",):
        return {"type": "MultiPoint", "coordinates": [_coords(p.text)[0] for p in el.iter(GML + "pos")]}
    if kind in ("MultiCurve", "MultiLineString"):
        members = [m[0] for m in el if m.tag in (GML + "curveMember", GML + "lineStringMember") and len(m)]
        return {"type": "MultiLineString", "coordinates": [gml_geometry(m)["coordinates"] for m in members]}
    if kind in ("MultiSurface", "MultiPolygon"):
        members = [m[0] for m in el if m.tag in (GML + "surfaceMember", GML + "polygonMember") and len(m)]
        return {"type": "MultiPolygon", "coordinates": [gml_geometry(m)["coordinates"] for m in members]}
    raise ValueError(f"Unsupported GML geometry {kind}")


def gml_feature(member):
    props, geometry = {"type": member.tag.split("}")[1], "gml_id": member.attrib.get(GML + "id")}, None
    for child in member:
        key = child.tag.split("}")[1]
        if key in ("lebenszeitintervall", "modellart"):
            continue
        if len(child) and child[0].tag.startswith(GML):
            if geometry is not None:
                raise ValueError(f"{props['gml_id']}: more than one geometry")
            geometry = gml_geometry(child[0])
        elif len(child) == 0:
            value = child.text.strip() if child.text and child.text.strip() else child.attrib.get(XLINK + "title") \
                or child.attrib.get(XLINK + "href")
            if value is None:
                continue
            props[key] = value if key not in props else f"{props[key]};{value}"
    if "bauwerksfunktion" in props:
        props["bauwerksfunktion_name"] = BAUWERKSFUNKTION.get(props["bauwerksfunktion"], "")
    if props["type"] == "AX_DammWallDeich":
        if "art" in props:
            props["art_name"] = DAMM_ART.get(props["art"], "")
        if "funktion" in props:
            props["funktion_name"] = DAMM_FUNKTION.get(props["funktion"], "")
    if props["type"] == "AX_Gewaesserachse":
        if "hydrologischesMerkmal" in props:
            props["hydrologischesMerkmal_name"] = HYDROLOGISCHES_MERKMAL.get(props["hydrologischesMerkmal"], "")
        if "breiteDesGewaessers" in props:
            props["breiteDesGewaessers_klasse"] = GEWAESSERBREITE.get(props["breiteDesGewaessers"], "")
    return {"type": "Feature", "geometry": geometry, "properties": props}


def gml_pages_to_geojson(pages):
    """Merge WFS 2.0 GML pages into one GeoJSON FeatureCollection in EPSG:25832 (legacy crs member)."""
    features, seen = [], set()
    for page in pages:
        root = ET.parse(page).getroot()
        for member in root.iter(WFS + "member"):
            for obj in member:
                f = gml_feature(obj)
                if f["properties"]["gml_id"] in seen:
                    raise ValueError(f"Duplicate object {f['properties']['gml_id']} across pages")
                seen.add(f["properties"]["gml_id"])
                features.append(f)
    return {"type": "FeatureCollection", "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::25832"}},
            "features": features}


# ---------------------------------------------------------------- main
def retrieve(data, source_names):
    bbox = acquisition_bbox(data)
    out, raw = data / "static/structures", data / "raw/structures"
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    sources, report = [], {}
    # each source independently: one unavailable server must not stop the others
    for name in ("osm", "atkis", "alkis"):
        if name not in source_names:
            continue
        try:
            report[name] = (retrieve_osm(data, bbox, out, raw, sources) if name == "osm"
                            else retrieve_aaa(name, data, utm_bbox(bbox), out, raw, sources))
        except Exception as e:   # noqa: BLE001 - reported per source, exit status set in main
            report[name] = {"error": f"{type(e).__name__}: {e}"}
    with open(out / "sources.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["source", "type", "provider", "url", "data_timestamp", "features",
                                          "licence", "file", "retrieved_utc", "bbox_degrees"])
        w.writeheader()
        for row in sources:
            w.writerow({**row, "retrieved_utc": stamp, "bbox_degrees": ",".join(map(str, bbox))})
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("retrieve")
    r.add_argument("--data", type=Path, default=DATA)
    r.add_argument("--sources", default="osm,atkis,alkis")
    s = sub.add_parser("summary")
    s.add_argument("--data", type=Path, default=DATA)
    args = ap.parse_args()
    if args.cmd == "retrieve":
        report = retrieve(args.data, set(args.sources.split(",")))
        print(json.dumps(report, indent=1, ensure_ascii=False))
        if any(isinstance(v, dict) and "error" in v for v in report.values()):
            raise SystemExit(1)
    else:
        path = args.data / "static/structures/sources.csv"
        print(path.read_text(encoding="utf-8") if path.is_file() else "No structures retrieved yet.")


if __name__ == "__main__":
    main()
