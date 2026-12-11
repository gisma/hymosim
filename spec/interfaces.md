# Interfaces of the modular pipeline

Paths are relative to the data directory. Implemented subsections describe the formats used by the current code. Contract subsections describe proposed interfaces. The current pipeline has provider-specific products, several readers and two separate branches for event simulation and monitoring. Time formats vary by file. The observation table uses UTC `Z`; event products generally use ISO 8601 with `+00:00`. [Pipeline map](modular_pipeline.md)

## M1 → M2 · Raw uplinks **(implemented)**

`raw/mikrotik-burgwald/uplinks/<device>.csv` is a byte copy of `data/<device>.csv` from the configured ingest source. The reader uses `received_at`, `payload_json`, `rssi` and `snr`. Fetch and stage are separate jobs in this repository.

`raw/mikrotik-burgwald/uplinks/sources.csv` records `device_id, source, revision, retrieved_at_utc, sha256, rows, status` where available. URLs have no source revision. Per-device read errors are recorded without removing prior observations. [Ingest code](../analysis/data_acquisition/monitoring_network/mikrotik.py)

## M2 · Observation series **(implemented)**

`observations/mikrotik/<device>.csv`, long format:

| Column | Content |
| --- | --- |
| `time_utc` | Uplink receive time, second precision |
| `device_id`, `family` | TTN device id; `DDS75-LB`, `PS-LB`, `SenseCAP` |
| `variable`, `value`, `unit` | `distance` m, `water_depth` m, `loop_current` mA, `probe_temperature` degC, `battery` V, `rssi` dBm, `snr` dB, `rainfall_as_reported` mm, `air_pressure` hPa, `air_temperature` degC, `air_humidity` % |
| `qc` | `ok`, `no_echo` (DDS75 distance 0), `sensor_flag_0`, `zero` (PS-LB depth 0), `loop_below_4mA` |

Receive time is not measurement time. The interval a value represents is not part of the uplink and must be documented per device family before aggregation.

`observations/mikrotik/coverage.csv`: uplinks, period and QC counts per device.

## M2 · Sensor assignment **(implemented in the registry)**

The [station registry](../station_management/README.md) is the sole authority for station, site, hardware, deployment and source-assignment metadata. SQLite schema 4 adds site watercourse/drainage context, expected sensor families, model reference selection, `streams`, `assignments` and complete original `source_records`. Storage and account/session databases are private. LoRaWAN gateways have independent inventory/location records; no sensor-to-gateway assignment exists.

`streams` links an exact collector/source identifier to inventoried hardware. `assignments` links a registry site and source stream to a deployment, geometry, review state and validity. Confirmed assignments require verified hardware/site records, exact deployment bounds, source evidence and a validity start; overlapping confirmed windows for one source are rejected. Analysis rechecks these conditions after subsequent inventory edits. Missing method geometry and unsupported collectors/families remain explicit blockers.

The separate public metadata contract is `published/stations/catalog.json`: `schema_version`, `revision`, and `stations`, whose records contain only stable public `id`, public `name`, classification `status`, and separately released optional WGS84 `longitude`/`latitude`. Internal identifiers, source paths, hardware metadata and private notes are excluded. Public selection is administered by authenticated administrators; publishing a site does not publish an unbound observed series.

`static/monitoring_network/sensor_assignment.csv` is historical migration evidence only. `derive_stage.py derive` reads the registry; `init` generates `exports/assignments.csv` beside its private database. The model builder similarly consumes `exports/model_sites.csv`, generated from selected registry sites, rather than reading the old planning GeoPackage. These projections are replaceable outputs and must not be edited as configuration.

| Column | Content |
| --- | --- |
| `site_id`, `watercourse`, `sensor_family` | Registry site identity and context; family from its measurement assignment |
| `device_id` | TTN device id |
| `reference_height_m` | DDS75: sensor face above the site's stage datum |
| `sensor_offset_m` | PS-LB: probe above the stage datum |
| `baro_corrected` | PS-LB: `yes`, `no`, `unknown` |
| `valid_from_utc`, `valid_to_utc` | Half-open window compared as timezone-aware instants. A confirmed assignment needs an exact start; an empty end is open within its deployment. |
| `source`, `note` | Who measured the geometry and when |
| `assignment_id`, `inventory_device_id`, `deployment_id`, `issues` | Registry identities and current analysis blockers; not public metadata |

## M2 · Stage series **(implemented)**

`derived/stage/<site_id>.csv`: `time_utc, site_id, device_id, stage_m, method, qc`, using the registry site ID. `derived/stage/report.csv` records status and accepted-value count per assignment, including unverified inventory/assignments, missing deployment/reference geometry/observations, unsupported families and `no_accepted_observations`. A `derived` row has accepted values. Reruns remove obsolete site outputs. `registry-input.json` records the assignment revision and source-file size/modification times; the workspace withholds outputs when those inputs change. PS-LB barometric status is copied as a flag. [Stage writer](../analysis/data_acquisition/monitoring_network/derive_stage.py)

## M2 · Discharge series (contract)

`derived/discharge/<site_id>.csv`: `time_utc, site_id, discharge_m3s, rating_id, qc`. `qc` marks values outside the rating's stage range. `derived/discharge/ratings.csv`: `rating_id, site_id, valid_from_utc, valid_to_utc, stage_min_m, stage_max_m, form, parameters, n_gaugings, source`. External gauges (HLNUG Niederwetter 25811255) enter the same table with `rating_id = provider`.

## M1 → M3 · Daily meteorology (contract)

Candidate sources include the course processing chain, meteoGermany and HYRAS-DE. The data source, time coverage and runnable integration still need agreement. No active job writes daily forcing for this interface.

## M1 · ICON-D2 mirrors and event inputs (implemented)

The own archive mirror uses `BURGWALDHYDRO_ICON_ARCHIVE` as its source. It requests `grid.nc` and the selected daily data and provenance files. It writes `raw/icon-d2-archive/sync/sync_log.csv` and `coverage_<start>_<end>.csv`. These are sync and file-presence records. The event reader uses triangle vertices and cell indices from `grid.nc` and `data/YYYY/MM/YYYY-MM-DD/TOT_PREC.nc` with run, lead and cell axes. It converts successive quarter-hour precipitation increments to five-minute depths at a uniform rate within each quarter-hour. [Mirror code](../analysis/data_acquisition/meteorology/icon_archive.R) · [Event reader](../analysis/data_acquisition/precipitation/icon_fields.py)

The Open-Meteo acquisition reads the mirrored grid, writes requested triangle positions to `raw/open-meteo/icon_d2/points.csv` and stores monthly gzip JSON responses. It records HTTP requests, returned cell coordinates and validation under `coverage/`. The event reader checks monthly precipitation axes and the selected hour values, then assigns five-minute depths using a uniform rate within each hour. It does not apply the acquisition sidecar as a prerequisite. [Monthly writer](../analysis/data_acquisition/meteorology/open_meteo.R) · [Event reader](../analysis/data_acquisition/precipitation/icon_fields.py#L70)

For both sources the event branch assigns model-cell centres to triangles. Area-weighted native triangles, general conversions of accumulated or mean meteorological fields and a continuous coverage policy remain part of the M3 design.

## M1 · Shared weather archive (implemented)

With `BURGWALDHYDRO_METEO_ARCHIVE` configured, the analysis client requests `dwd.stations-rs05`, `dwd.radolan-yw` and `dwd.icon-d2` bundles via the archive CLI. It reads schema-version 1 manifests and checks payload size and SHA-256. Station exports supply `stations.csv` and `precipitation.csv.gz`. YW NetCDF supplies depth in mm, radar flags, a projected 1 km grid and five-minute UTC bounds. The reader checks the bounds against both the request and manifest. Native ICON-D2 provides a grid with triangle vertices and accumulated `TOT_PREC` at selected leads. It checks the forecast reference time, lead list, precipitation units and consistent grid selection across runs. Local Open-Meteo months remain a separate event input. [Archive client](../analysis/data_acquisition/precipitation/shared_weather.py) · [ICON reader](../analysis/data_acquisition/precipitation/icon_fields.py)

## M1 · Complete operational ICON-D2 run

`dwd.icon-d2-forecast` provides one 48-hour `TOT_PREC` run from the same
catalogue. The version-1 manifest binds 193 cumulative leads from +0 to
+48 hours to one UTC model start. NetCDF carries 192 15-minute depths in
mm and explicit UTC bounds, plus the native triangle grid and provenance.
Use the archive status to select a fresh complete run. The Burgwald
adapter rechecks the exact lead list, reference time, time bounds, units,
grid/cell identities and payload checksums.

`derived/forecast-inputs/<UTC-run>/` retains the validated bundle used
in modelling. In `operations/`, `forecast-input.json` reports adapter
readiness and `forecast-status.json` tracks model preparation, jobs and
errors. The public catchment series endpoint returns the model start,
UTC interval pairs and the area-weighted depth series in mm. It serves
Rotes Wasser 101 and Bentreff `t108` when the archive product is released.
[Adapter](../analysis/data_acquisition/precipitation/forecast_bundle.py) ·
[Public weather API](../webserver/README.md#public-weather-and-model-results).

## M3 · Forcing per outlet (contract)

`forcing/<outlet_id>/<product>.csv`:

| Column | Content |
| --- | --- |
| `outlet_id` | From `derived/catchments/delineation.gpkg`, or an external gauge id |
| `product` | e.g. `dwd_station_idw`, `radolan_rw`, `radolan_yw`, `mikrotik_rain`, `meteogermany_tmk`, `icon_d2_archive`, `openmeteo_icon_d2`, `hyras_de` |
| `interval_start_utc`, `interval_end_utc` | The interval the value represents |
| `variable`, `value`, `unit` | `precipitation` mm, `air_temperature` degC, `dew_point_temperature` degC, `relative_humidity` %, `air_pressure` hPa, `wind_speed` m/s, `eastward_wind` m/s, `northward_wind` m/s, `surface_direct_shortwave` W/m², `surface_diffuse_shortwave` W/m², `surface_net_longwave` W/m², `sunshine_duration` h, `pet` mm (with `method`) |
| `coverage` | Fraction of the catchment area with valid input |
| `provenance_id` | Reference into the product's source table |

The proposed recipe records source selection and fallbacks by variable. The design prioritises RADOLAN, station interpolation and then ICON for precipitation. For temperature, humidity, radiation and wind the proposed order is stations, Open-Meteo, the own ICON archive and then HYRAS daily values. The current Itzi recipe selects a single prepared event product or a synthetic pulse and does not apply these fallbacks.

## Event rainfall on a case grid (implemented)

`derived/events/station_<id>/<window>/<product>/` contains `product.json`, `intervals.csv` with model-grid rain volume and catchment mean depth, `rain_###.asc.gz` in mm/h, and `frames/` in mm per five minutes. Station products add `loocv.csv`. Archive-backed products record source manifests under `provenance.weather_bundles`. Their product IDs include a 16-character SHA-256 prefix derived from the manifests. IDs omit case-grid versions, and local inputs use the unsuffixed IDs without source revisions. Itzi also accepts prepared case and viewer rainfall and synthetic pulses. [Event files](../analysis/data_acquisition/precipitation/README.md) · [Run input reader](../analysis/modelling/dynamic/itzi/job_input.py)

## M4 · Model run output (contract)

`runs/<run_id>/recipe.json` (model, version, outlet, period, forcing products, parameters) and `runs/<run_id>/<outlet_id>.csv` with `time_utc, variable, value, unit`. Each model reports discharge as `discharge` m³/s and its own storage and flux terms under their documented names. The current Itzi implementation has a different layout. It uses `jobs/<id>/status.json` for settings and status and `jobs/<id>/result/` for the summary, water budget, model files and published layers. Data tasks use `tasks/<id>/status.json`. [Job protocol](job_protocol.py) · [Task protocol](task_protocol.py) · [Run control](../analysis/run_control/README.md)

## M5 · Evaluation (contract)

`evaluation/<run_id>/<outlet_id>.csv`: metric, period, value, observation series id. Calibration is a separate step and is not part of the first build.
