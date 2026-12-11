# Data acquisition

Regional examples require an explicit application definition, such as
`HYMOSIM_APPLICATION=/path/to/burgwaldhydro/application.json`, and an external
`BURGWALDHYDRO_DATA=/path/to/data`. The latter environment key is retained for
compatibility. Choose authorized input paths; do not infer a local dataset from
the core checkout location. Public weather acquisition remains in the existing
adapter. These examples do not enable a collector or release project data.

The R entry point currently combines provider downloads with a local pilot bootstrap. The course project is the workflow reference for the provider-based acquisition. The current static job still stages course files, so a clean build from primary sources is incomplete. The entry point runs from the command line or from a scheduler. Dates are in UTC. The start date is inclusive and the end date is the upper boundary of the window. The commands below use the date window also expected by the legacy station-layer publisher.

```sh
Rscript analysis/data_acquisition/retrieve.R all 2025-11-28 2026-11-28
Rscript analysis/data_acquisition/test_retrieval.R
```

Run from the repository root. Select one job with `static`, `elevation`, `watercourses`, `soils`, `land-use`, `stations`, `radar`, `icon-archive`, `open-meteo` or `satellite`. The `all` selection excludes `elevation`, `watercourses` and `open-meteo`. It includes `icon-archive` only if a source is configured. The independent [structures command](geodata/README.md#hydraulic-structures-structurespy) is outside the R dispatcher. R dependencies vary by job. [Dispatch and defaults](retrieve.R)

The local Open-Meteo job uses `filelock` to prevent concurrent retrievals. It validates the point order, hourly UTC axis, variables and units before publishing a monthly response. Existing month files can be reused with matching coverage records or validated locally by a later retrieval. Invalid responses and rate limits can leave partial coverage with a successful command exit. In local weather mode the web status reads the validation records under `raw/open-meteo/icon_d2/coverage/` and displays validated hours, complete months, and any unverified files.

Pass the same two dates to `test_retrieval.R` to also check staged geodata, station interval uniqueness, radar archive coverage, and any CMORPH files. The data checks use `terra` and `ncdf4` in addition to the packages above.

The default data directory is `../burgwaldhydro-data` beside the repository. Set `BURGWALDHYDRO_DATA` to use a different directory. Set `BURGWALDHYDRO_COURSE` and `BURGWALDHYDRO_NETWORK` to override the local source repositories. Raw downloads are grouped by provider and product. The station series contains only intervals in the requested window. Provider ZIPs can contain additional dates.

## Shared weather archive

Set `METEODOCK_ARCHIVE` to the same archive root for the webserver, worker and any direct analysis commands. Set `METEODOCK_CLI` if the executable is outside the runtime's PATH or has a different name. The default executable is `meteodock`. The older `BURGWALDHYDRO_METEO_ARCHIVE` and `BURGWALDHYDRO_METEO_CLI` names remain fallbacks; explicit MeteoDock settings take precedence. The workspace archive check runs the command below and verifies that the catalogue contains `dwd.stations-rs05`, `dwd.radolan-yw` and `dwd.icon-d2`. Preparing a requested event exercises its actual bundle and coverage checks. [Archive client](precipitation/shared_weather.py)

```sh
python3 -m analysis.data_acquisition.precipitation.shared_weather
```

In this mode, the R dispatcher skips the four local weather jobs in `all` and rejects direct calls to `stations`, `radar`, `icon-archive` and `open-meteo`. The daily Open-Meteo script exits early. Stored Open-Meteo months remain inputs to the event reader. [Retrieval dispatcher](retrieve.R) · [Daily script](meteorology/open_meteo_daily.sh) · [Event reader](precipitation/icon_fields.py)

The complete 48-hour forecast is a separate catalogue product for the
operational model workflow. Use the same CLI and archive environment
for forecast status and export. The weather view uses the complete DWD
bundle for catchment precipitation. The legacy archive check above
covers the three event-input products. [Operational forecast](precipitation/README.md#operational-48-hour-forecast).

## Direct elevation retrieval

Use a fresh data directory for the native HVBG DGM1 and DOM1 retrieval.

~~~sh
BURGWALDHYDRO_DATA=/path/to/data Rscript analysis/data_acquisition/retrieve.R elevation 2025-11-28 2026-11-28
~~~

The elevation job uses the acquisition GeoPackage when available, or the configured
Burgwald starting bounds. The dates are entry-point arguments only for this job.
The inherited static job still runs when the full legacy suite is selected.

The adapter requests the configured coverage IDs `he_dgm1` and `dom1`. The
adapter transforms the requested extent to EPSG:25832, derives tile bounds and
issues GetCoverage requests for one-metre grids. Each tile is checked against
the expected grid. The original tiles remain under raw/hvbg. The validated
mosaics are published together under static/terrain with a CSV per product
recording tile coordinates, request URLs, filenames and file timestamps. The
job reuses a package for the same extent and rejects an existing legacy package
at the destination.
[DGM1 GetCapabilities](https://inspire-hessen.de/raster/dgm1/ows?SERVICE=WCS&VERSION=2.0.1&REQUEST=GetCapabilities) ·
[DOM1 GetCapabilities](https://inspire-hessen.de/raster/dom1/ows?SERVICE=WCS&VERSION=2.0.1&REQUEST=GetCapabilities) ·
[HVBG service directory](https://hvbg.hessen.de/geoinformation/geodateninfrastruktur/geoportal-hessen/inspire-standardisierte-geodatendienste#downloaddienste-wcs)

## Direct watercourse retrieval

~~~sh
BURGWALDHYDRO_DATA=/path/to/data Rscript analysis/data_acquisition/retrieve.R watercourses 2025-11-28 2026-11-28
~~~

This job reads the public Mikrotik map, preserves the original measurement points
and retrieves two separate line layers over the same acquisition extent. ATKIS
comes from the HVBG Hydro Network WatercourseLink collection. The download
follows provider pagination and checks the reported count and unique identifiers.
OpenStreetMap comes from a public Overpass instance. The query selects the same
five linear waterway classes used in the delineation workflow: river, stream,
canal, drain and ditch. The raw responses and the exact request URLs are
retained. The dates are entry-point arguments only for these products.

[HVBG service directory](https://hvbg.hessen.de/geoinformation/geodateninfrastruktur/geoportal-hessen/inspire-standardisierte-geodatendienste#downloaddienste-api) ·
[OpenStreetMap attribution and licence](https://www.openstreetmap.org/copyright)

## Source inventory

| Source | Output and scope |
|---|---|
| Pilot geodata staged from the course checkout | DGM1, DOM1, OSM watercourses and land use, a 100 m CORINE raster, and the already derived canopy height and cover. The static job copies these files from configured course paths. The optional delineation terrain extension does not replace the `static/terrain/dgm_1m.tif` input used by the station case builder. |
| Station inventory | The Burgwald registry owns site context and WGS84 positions. Static/watercourse acquisition uses its generated model-site projection for the acquisition extent. The former XLSX/map-derived planning GeoPackage is retained as migration evidence and is not refreshed as a parallel inventory. [Registry interface](monitoring_network/registry.R) |
| Official soils and land use | BFD50 soil groups, field capacity and available field capacity to 1 m from HLNUG. BFD5L texture groups (`BODENART`, layer M46) from the agricultural soil survey; forest is not covered by that survey. Actual land use from the simplified ALKIS service. Source pages are retained. Features intersect the query envelope and can extend beyond it. [BFD50 service](https://umweltdaten.hessen.de/arcgis/rest/services/boden/bfd50/MapServer) · [BFD5L service](https://geodienste-umwelt.hessen.de/arcgis/rest/services/boden/bfd5l/MapServer/layers) · [ALKIS service metadata](https://www.geoportal.hessen.de/mapbender/php/mod_exportIso19139.php?url=https%3A%2F%2Fwww.geoportal.hessen.de%2Fmapbender%2Fphp%2Fmod_featuretypeISOMetadata.php%3FSERVICE%3DWFS%26outputFormat%3Diso19139%26Id%3D4520) |
| DWD station precipitation | Five-minute precipitation depth in mm with quality flags, the nominal UTC interval, and archive provenance. Selects stations near the extent using a 50 km buffer from the course workflow. Historical observations take precedence over recent observations when both have data. When today's intervals are requested, the `now` feed can fill gaps in the recent archive. The nominal timestamp preserves the provider's instrument-dependent timing. [DWD product description](https://opendata.dwd.de/climate_environment/CDC/observations_germany/climate/5_minutes/precipitation/DESCRIPTION_obsgermany-climate-5min-rr_en.pdf) |
| RADOLAN RW and YW | Native daily DWD archives with separate coverage lists for hourly RW and five-minute YW. Recent missing archive days can be filled with available live HDF5 files. Live RW uses only the :50 files to retain non-overlapping hourly totals. Coverage of daily archives describes file availability. [RW daily archives](https://opendata.dwd.de/climate_environment/CDC/grids_germany/hourly/radolan/recent/asc/) · [YW daily archives](https://opendata.dwd.de/climate_environment/CDC/grids_germany/5_minutes/radolan/recent/) |
| ICON-D2 archive | `retrieve.R icon-archive START END` uses rsync from `BURGWALDHYDRO_ICON_ARCHIVE` (local path or `host:/path`) into `raw/icon-d2-archive/`. It requests `grid.nc` and the selected daily data and provenance paths, logs the sync and counts files by day. The count does not establish lead coverage. The event reader uses triangle vertices and `TOT_PREC` only. [Mirror implementation](meteorology/icon_archive.R) · [Event reader](precipitation/icon_fields.py) |
| Open-Meteo ICON-D2 | `retrieve.R open-meteo START END` requests monthly hourly chunks beginning at the configured archive start of 24 Nov 2022. It selects native ICON-D2 cell centres from the mirrored grid whose triangles intersect the acquisition extent and requests 22 variables. It records returned coordinates, validation and request status. Complete valid chunks are reused. The validator accepts matching native centres or the configured approximate regular-grid coordinates. Validating regional continuity or the runtime availability of all months requires actual files. [Monthly writer](meteorology/open_meteo.R) |
| Satellite precipitation | The CMORPH job requests hourly NetCDF files and records source URLs and hourly coverage. The dispatcher has no IMERG job. [Satellite acquisition](precipitation/satellite.R) |

The acquisition envelope starts with the course bounds of 8.70–9.00° E and 50.85–51.05° N. The inventory import extends the envelope only if a georeferenced site falls outside. The terrain staged from the course keeps its original coverage. Delineation records candidate coverage and upstream extension separately. Its candidate extent does not update the static acquisition extent. [Delineation](../model_core/README.md)
