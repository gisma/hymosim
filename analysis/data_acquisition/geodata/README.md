# Geospatial data

The acquisition commands stage terrain, surface heights, watercourses, vegetation, and a land-cover reference from the Burgwald course project. They offer native DGM1 and DOM1 and separate watercourse acquisition, ALKIS land use, three BFD50 soil layers and BFD5L agricultural texture groups for the acquisition extent. Source paths and responses are retained. See the [acquisition guide](../README.md) for the commands and data directory.

## Hydraulic structures (`structures.py`)

Bridges, culverts and piped watercourses, embankments, dams and weirs for the acquisition extent, from OpenStreetMap (Overpass) and from the HVBG open-data WFS for ATKIS Basis-DLM and ALKIS (simple-feature schema: `AX_BauwerkImGewaesserbereich`, `AX_BauwerkImVerkehrsbereich`, `AX_DammWallDeich`, `AX_Gewaesserachse`, `AX_Gelaendekante`, requested only if the service lists them). Raw responses are kept under `raw/structures/`, results and provenance under `static/structures/`. Standard library only; GML pages are read with the standard library and written as GeoJSON (EPSG:25832) with the AdV code names added.

~~~sh
python3 -m analysis.data_acquisition.geodata.structures retrieve            # osm, atkis, alkis
python3 -m analysis.data_acquisition.geodata.structures retrieve --sources osm
python3 -m analysis.data_acquisition.geodata.structures summary
~~~

This command publishes the regional structure inventory. Itzi case preparation selects the ATKIS culvert features that intersect the catchment and writes a local inventory for field review. The hydraulic surface and solver inputs use the existing terrain and parameterisation. [Case inventory](../../modelling/dynamic/itzi/README.md#atkis-culvert-inventory)
