# Run control

The worker is an independent analysis entry point. It reads `jobs/<id>/status.json` and `tasks/<id>/status.json` in the data directory. In watch mode it checks one data task and one model job per cycle, using per-record locks. Commands and status are separate from the source repository. [Worker](worker.py) · [Job protocol](../../spec/job_protocol.py) · [Task protocol](../../spec/task_protocol.py)

- `prepare_case.py` checks catchment eligibility, builds the case and publishes its legacy input layers and snapshot. It uses the fixed October event and legacy station retrieval unless called internally with another window. Existing manifests and layer markers skip individual steps. The ready predicate does not verify the full publication. [Case preparation](prepare_case.py) · [Case registry](../../spec/cases.py)
- Data task status follows subprocess exit codes. After the lock is free, a task left running by an interrupted worker is marked failed with a resubmission message. Its previous data files may still exist. [Task execution](worker.py#L40)
- New model jobs require an eligible station case and Itzi settings. The worker starts the Itzi runner, follows its progress log and handles stop requests during model execution. An existing summary can resume post-processing. [Model job execution](worker.py#L92)
- Published results depend on the available solver artifacts. The worker conditionally creates time layers, runs the rainfall check and exports NetCDF. An attempted NetCDF export that fails is reported as a job failure. A passing model budget, positive outflow and an absent or passing rainfall check can suffice for completion. NetCDF and the rainfall audit are required separately by the pinned replay. [Rainfall check](rainfall_checks.py) · [NetCDF export](export_netcdf.py) · Regional reference replay (private regional application)

## Operational 48-hour forecast

The optional forecast lane consumes the newest fresh complete DWD run through
the shared weather adapter. With `scheduler = "worker"`, the watch process
polls at `poll_minutes`. With `scheduler = "cron"`, use the separate Burgwald
Cron entry to queue a check at minute 0. The archive has its own collection
schedule. The Burgwald scheduler skips overlapping work and reuses an existing
job for the same case and prepared product. Check `operations/forecast.json`
for settings, `operations/forecast-input.json` for adapter readiness and
`operations/forecast-status.json` for preparation and model state.

For an existing Cron-managed configuration, a manual tick submits one
eligible check. The worker must be running to process the queued task.

~~~sh
python3 -m hymosim --application /path/to/application.json forecast --data /path/to/data tick
~~~

The operational task prepares the configured application cases separately
and queues the experimental Itzi jobs. BurgwaldHydro initially selects 101/108;
that selection is not a framework-wide constant. A missing or stale input blocks
preparation. Inspect task and job logs for any remaining failures before
resubmission. [Scheduler](operational.py) · [Forecast forcing](../modelling/forcing/README.md#experimental-icon-d2-forcing)
· [Public views](../../webserver/README.md#public-weather-and-model-results).

## Green-Ampt event handling and saved parameter maps

Run input preparation applies losses to the selected gross-rainfall window in
`job_input.spatial_rain()` and saves parameters plus effective rainfall in the
working result. `run_pilot.py` publishes them with the result on success. A
forecast product already holds those artifacts; the job reuses its effective
rain and the viewer can read its maps before hydraulic completion. An ordinary
window initializes cumulative infiltration at its first interval; a subset of
a prepared effective-rain product retains the full product's preceding history.
The recipe preview identifies whether its volume is gross or already effective.

The setup preview reads saved rainfall-product parameters only. Run-result maps
prefer the result's parameter directory, then the job's pinned product. Neither
reader prepares missing sources or substitutes another catchment.
[Detailed source-to-result workflow and audit trail](../../docs/green_ampt_workflow.md).

## Reference-application scheduling, retention and runtime controls

Administrators can use `/settings` to enable/disable automatic forecasting and
rotation, set the daily Europe/Berlin hour, additional check spacing, 1 h / 6 h
gross-rain thresholds, retention days and OpenMP threads. Initial defaults are
03:00, extra 3-hour checks at 15/20 mm in the next 24 h, and seven days. The
project group must decide the final values. An hourly Cron tick may remain;
off-hours do not enqueue model cycles. The weather collector is separate.

`forecast_trigger.py` reads only validated adapter exports and uses native cells
containing active model-cell centres. `retention.py --data /path/to/data --days 7
--dry-run` previews expired automatic jobs. Enabled maintenance moves finished
automatic jobs to a one-day recovery area, then purges them. Manual, active and
protected jobs and all shared weather inputs remain. `runtime.py` reads the
profile's `itzi_threads` when a new solver starts; it does not change an active
process. The existing worker therefore need not be restarted for these controls.

`display_layers.py --data /path/to/data --run <job-id>` backfills prepared display
sums without another hydraulic run. It is also called by time-layer publication.
Read [the manual](../../docs/manual/README.md) for precise clock, provenance,
reconstruction, storage and review semantics.

## Explicit catchment batches

Administrators can select individual, all-ready or all-eligible measurement-site
cases in `/settings`, without changing the existing default list automatically.
An explicit prepare/compute/both action queues `catchment_batch`; the worker
rechecks eligibility, prepares missing cases if requested and submits manual
forecast jobs through the existing adapter. New manual jobs are not rotated.
An already active matching result can be reused with a manual-retention marker.
Scientific review/hold flags are never implicitly released. Full tributary-mouth
domains were explicitly deferred by the project lead.
