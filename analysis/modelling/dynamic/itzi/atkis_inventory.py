"""Publish the ATKIS culvert inventory for a station case."""

import argparse
import json
from pathlib import Path

from osgeo import ogr

from analysis.model_core.build_domain import reference
from spec import cases
from spec.job_protocol import store

SOURCE = Path("static/structures/atkis_AX_BauwerkImGewaesserbereich.geojson")
FILENAME = "atkis_culverts.geojson"
FUNCTIONS = {
    "2010": "culvert",
    "2011": "pipe culvert",
    "2012": "inverted siphon",
    "2013": "water tunnel",
}


def publish(data, domain, output):
    """Keep the original inventory geometry and identifier for each intersecting object."""
    inventory = ogr.Open(str(data / SOURCE))
    vectors = ogr.Open(str(domain / "domain.gpkg"))
    layer = inventory.GetLayer()
    catchments = vectors.GetLayerByName("catchment")
    if catchments is None:
        raise ValueError(f"{domain} has no catchment layer")
    catchment = catchments.GetNextFeature()
    if catchment is None:
        raise ValueError(f"{domain} has no catchment geometry")
    boundary = catchment.GetGeometryRef()
    crs = reference(25832)
    references = (layer.GetSpatialRef(), catchments.GetSpatialRef())
    if any(spatial_ref is None or not spatial_ref.IsSame(crs) for spatial_ref in references):
        raise ValueError("ATKIS inventory and catchment must use EPSG:25832")

    layer.SetSpatialFilter(boundary)
    codes = ", ".join(f"'{code}'" for code in FUNCTIONS)
    layer.SetAttributeFilter(f"bauwerksfunktion IN ({codes})")
    features = []
    for feature in layer:
        geometry = feature.GetGeometryRef()
        if geometry is None or not geometry.Intersects(boundary):
            continue
        code = str(feature["bauwerksfunktion"])
        features.append({
            "type": "Feature",
            "geometry": json.loads(geometry.ExportToJson()),
            "properties": {
                "atkis_id": feature["identifier"],
                "function_code": code,
                "kind": FUNCTIONS[code],
                "within_catchment": geometry.Within(boundary),
                "hydraulic_status": "mapped; hydraulic dimensions required",
            },
        })
    features.sort(key=lambda feature: feature["properties"]["atkis_id"])
    store(output / FILENAME, {
        "type": "FeatureCollection",
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::25832"}},
        "source": SOURCE.as_posix(),
        "features": features,
    })
    return len(features)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=cases.DATA)
    parser.add_argument("--station", required=True, help="Station identifier, e.g. 101")
    args = parser.parse_args()
    case = cases.case_name(args.station)
    try:
        paths = cases.runnable(args.data, case)
    except ValueError as error:
        parser.error(str(error))
    count = publish(args.data, paths.domain, paths.case)
    print(f"{case}: {count} ATKIS culvert candidates in {paths.case / FILENAME}")


if __name__ == "__main__":
    main()
