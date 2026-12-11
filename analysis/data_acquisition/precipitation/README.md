# Precipitation data

Event preparation uses DWD five-minute station precipitation, RADOLAN YW and precipitation from two ICON-D2 sources. RW and CMORPH are acquisition products outside the Itzi event workflow. [Acquisition guide](../README.md) · [Event builder](event_fields.py)

## Event rainfall products

A prepared station case supplies the grid, active cells and terrain. The workspace accepts a past window aligned to five minutes and at most three days long. The builder uses NumPy and SciPy. Native ICON-D2 and shared YW require NetCDF4. Shared YW projection handling uses pyproj for the ODIM grid.

~~~sh
python3 -m analysis.data_acquisition.precipitation.event_fields build \
  --data /path/to/data --case station_101 --start 2026-10-08T04:25 --end 2026-10-08T10:25 \
  --source stations --method ordinary_kriging --params '{"model":"exponential","neighbours":16,"radius_km":50}'
python3 -m analysis.data_acquisition.precipitation.event_fields build \
  --data /path/to/data --case station_101 --start 2026-10-08T04:25 --end 2026-10-08T10:25 \
  --source radar --method nearest
~~~

| Source | Processing and limits |
|---|---|
| Stations | Nearest, IDW, ordinary kriging or elevation-drift kriging. Requires three accepted stations per interval after QN screening. Kriging uses a pooled variogram and station holdout refits. Unsupported cell estimates become zero with local inputs and fail the build with archive bundles. Failed holdouts can still yield nonfinite error metrics in either mode. |
| RADOLAN YW | Nearest containing pixel or bilinear remapping to cell centres. The local reader uses daily binary YW tar files and interprets the member stamp as the interval start. The shared reader uses five-minute NetCDF time bounds and accepts the legacy 900-pixel and ODIM grids. Both reject nonfinite mapped catchment depths. |
| Own ICON-D2 | Case cell centres are assigned to native triangles. Quarter-hour depths use differences of `TOT_PREC` leads from the same run. Negative increments are clipped and rates are assumed uniform over three five-minute bins. |
| Open-Meteo ICON-D2 | Case cell centres are assigned to triangles from the requested points. The reader selects monthly files by the rounded hour end and spreads the hourly total through twelve five-minute bins. It checks the requested precipitation hours and does not read the month validation sidecars. |

[Station and radar methods](event_fields.py) · [ICON readers](icon_fields.py) · [Workspace task](../../../spec/task_protocol.py#L35)

The local workspace can retrieve inputs before preparing an event. In shared weather mode, station and YW event requests use the archive to fill missing observations on demand. The native short-lead ICON-D2 event reader uses verified archive fields. Open-Meteo events use existing local monthly files. [Archive setup](../README.md#shared-weather-archive)

Output is `derived/events/station_<id>/<start>_<end>/<product>/`. The folder holds `product.json`, interval volumes and average depths in `intervals.csv`, model rates in `rain_###.asc.gz` (mm/h) and viewer depths in `frames/` (mm per five minutes). Station products also have `loocv.csv`. The builder reuses an existing product at the same identifier. Archive-backed IDs end in `-archive-<hash>`, derived from the recorded bundle manifests. Case-grid versions and local source revisions are outside this identity. [Product writer](event_fields.py#L482)

The optional YW timing diagnostic compares daily binary YW with hourly RW and station observations. It writes results under `derived/checks/yw_timing/`. Use the production reader's `member_stamp` function for the current start-stamp convention. [Diagnostic](check_yw_timing.py) · [Timestamp conversion](radolan_yw.py#L58)

## Operational 48-hour forecast

The Burgwald adapter takes its model start from the archive status and
exports a bundle for `dwd.icon-d2-forecast` when a fresh complete run is available.
Use a retained explicit UTC start to check or replay an archived run.
The model input preserves all 192 quarter-hour depths and UTC bounds
and is saved under `derived/forecast-inputs/` before preparation.

~~~sh
python3 -m analysis.data_acquisition.precipitation.shared_weather --forecast-output /path/to/new/bundle
~~~

For `station_101` and `station_108`, the model workflow assigns native
triangles to active case cells and spreads each quarter-hour depth
evenly across three five-minute bins. The public DWD chart
calculates a triangle-overlap-weighted mean on the Rotes Wasser 101 and
Bentreff `t108` polygons. Both use the same validated DWD depths.
[Forecast input](forecast_bundle.py) · [Chart series](forecast_hyetograph.py)
· [Operational forcing](../../modelling/forcing/README.md#experimental-icon-d2-forcing).
