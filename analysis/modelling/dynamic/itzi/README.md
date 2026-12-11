# Itzi event pilot

The active hydraulic adapter runs station-based cases on a 10 m EPSG:25832 grid. Rotes Wasser 101 is the default case and the source-controlled replay reference. The data directory supplies the actual terrain, rainfall and case files required to run it. [Case layout](../../../../spec/cases.py) · [Itzi run recipe](../../../../spec/pilot_recipe.py)

## Prepare a station case

Run from the repository root with Python, GDAL bindings, NumPy and NetCDF4. The legacy station publication also uses SciPy. The case requires an eligible delineation and the acquisition layers and raw rainfall for the fixed October event. The station publication reads the DWD retrieval window named `2025-11-28_2026-11-28`.

~~~sh
/usr/bin/python3 -m analysis.run_control.prepare_case --station 101 --data /path/to/data
~~~

The domain includes the selected catchment, measurement and calculation points, associated geospatial source paths, 10 m mean terrain and CORINE land cover. The hydraulic package uses the aligned DGM surface without explicit structure conditioning. Its Manning raster is derived from a CORINE lookup with working coefficients. Soils, vegetation and ALKIS references in the domain manifest are not solver inputs. Fresh cases use a type-4 outlet cell held at zero water depth. The separate open-edge code is disabled by default. [Station domain](../../../model_core/build_domain.py) · [Hydraulic preparation](prepare.py)

Case preparation packages the default 8 October 2026, 04:25–10:25 UTC radar event. It writes cropped native depth, time bounds and flags in NetCDF, plus five-minute model-grid mean rates in GeoTIFF. It checks the rates against the intersection-weighted native rain volume. It also publishes the older four-gauge IDW layers for the case. The workspace's newer event builder is a separate path with selectable methods and inputs. [Radar preparation](prepare.py#L237) · [Older input layers](../../../run_control/time_layers.py) · [Event products](../../../data_acquisition/precipitation/README.md)

## ATKIS culvert inventory

When the regional ATKIS inventory is available, case preparation writes `atkis_culverts.geojson` alongside `case.json`. It selects the intersecting culverts, pipe culverts, inverted siphons and water tunnels. It retains source object identifiers and full lines in EPSG:25832. The inventory indicates whether a mapped line is wholly within the catchment. Entries are candidates with hydraulic dimensions still required.

Refresh the inventory of an existing prepared case with the analysis Python that provides GDAL.

```sh
/usr/bin/python3 -m analysis.modelling.dynamic.itzi.atkis_inventory --station 101
```

## Run a technical pulse

The runner requires the Itzi version in the case manifest (26.6 for newly prepared cases) and checks for GRASS 8.4 or newer. Activate the external environment or supply `--grass` and `--itzi`. The unconfigured runner uses a dry start and zero infiltration with 20 mm/h for 30 minutes and another 30 minutes dry. The default maximum step is 0.25 s and CFL is 0.4. The direct script checks the budget against the imposed rainfall and does not require positive outflow for the summary's pass flag. The worker adds its own positive-outflow check. [GRASS and Itzi runner](run_pilot.py) · [Run forcing](job_input.py) · [Worker checks](../../../run_control/worker.py)

~~~sh
python -m analysis.modelling.dynamic.itzi.run_pilot --case /path/to/data/derived/itzi/station_101
/usr/bin/python3 -m analysis.modelling.dynamic.itzi.test_pilot --data /path/to/data --require-run
~~~

The test script checks the prepared files and checks a saved synthetic run when required. An observed or forecast event uses the configured rainfall input with spatial Green-Ampt preprocessing or a scalar constant infiltration comparison. Green-Ampt derives provisional BFD50/CORINE parameters and passes effective rain to Itzi with zero further loss. These are exploratory surface-flow simulations, not field-calibrated catchment forecasts. [Consolidated manual](../../../../docs/manual/README.md) describes the two initialization paths and saved parameter maps. [Pilot file and result checks](test_pilot.py) · [Scientific assumptions](../../../../SCIENCE.md)

## Experimental 48-hour forecast jobs

The operational lane queues Itzï for Rotes Wasser 101 and Bentreff 108
with 576 five-minute effective-rain intervals from one complete DWD
forecast. Green–Ampt processing prepares the rain input before the solver
runs. Use the job's settings, rain audit and budget to inspect the outcome.
Eligible outputs appear in the public model view with experimental labelling.
The standard-day replay below remains the fixed technical reference.
[Run control](../../../run_control/README.md#operational-48-hour-forecast)
· [Forcing assumptions](../../forcing/README.md#experimental-icon-d2-forcing).

## Replay the pinned Rotes Wasser reference

The reference manifest specifies the older open southern outlet, the 10 m hydraulic case, the RADOLAN YW nearest event on 8 October 2026 from 05:10 to 07:10 UTC, GRASS 8.5.0, Itzi 26.6 and four threads. It lists SHA-256 fingerprints of the necessary input files and configured baseline volumes. The input snapshot must be supplied separately. A newly prepared type-4 case is not compatible with this reference. Reference manifest (private regional application)

~~~sh
/usr/bin/python3 -B -m analysis.run_control.verify_itzi_reference \
  --data /path/to/reference-data \
  --work /tmp/burgwald-itzi-101-replay \
  --grass /path/to/bin/grass --itzi /path/to/bin/itzi
~~~

The replay checks solver versions and input hashes, stages an isolated run in the new output directory and invokes the normal worker. It requires the expected time window, a passing rainfall audit and water budget and a NetCDF file. It prints the differences from the configured baseline volumes without enforcing numerical equivalence. Replay implementation (private regional application)
