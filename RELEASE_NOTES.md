# HyMoSim 0.1.0

HyMoSim is a reusable framework for hydrological monitoring, environmental-data
integration and modular simulation, designed and developed by Chris Reudenbach.
BurgwaldHydro is a separate regional application; MeteoDock is a separately
versioned meteorological upstream. Neither package is required for core startup.

## Included

- Station/site/device/deployment registry, reviewed observation assignments,
  supported CSV ingest and derived stage with protected operational state.
- Prepared catchments, explicit reference events, rainfall interpolation and
  grid/time/unit/provenance checks. Acquisition remains in MeteoDock.
- Itzi event execution and recurring experimental 48-hour forecasts, spatial
  Green-Ampt rainfall preprocessing, job queues and numerical budget checks.
- Public/private result projections, gross/effective rainfall and infiltration
  totals, configurable display intervals, catchment overview and linked static
  whole-run comparisons with bilingual context help.
- Independent and explicitly combined installation, versioned application context,
  installed entry points and application-owned help/PDF resources.
- Strict weather-bundle payload/quantity/time/grid checks, confined application
  resources, generic data-root selection and valid IANA schedule timezones.

## Final packaging corrections

The science extra and full Linux installer include PyProj, needed by the existing
ODIM RADOLAN projection path. Full preflight checks it in both worker and GIS Python;
two regressions verify that a missing projection runtime or worker GDAL array
support cannot be reported ready. Preflight writes/reads a tiny in-memory GDAL
raster in both Python environments to detect array-library incompatibilities.
Package metadata includes the README, source URL, consistent 0.1.0 version and
sole-author CFF citation. No scientific calculation method or operating policy was
changed for final packaging. These packaging changes are isolated from live workers.

Legacy station/radar/ICON/Open-Meteo download and archive-mirror entry points are retired even when
MeteoDock is unconfigured; missing adapter configuration fails explicitly. Cached
historical Open-Meteo replay remains available. Malformed event-task requests fail
before queue creation. Adapter observation requests drain progress and JSON output
concurrently to avoid a pipe deadlock on large manifests. Non-security product IDs
retain their SHA-1-derived spelling with an explicit non-security marker.

The licence-text inventory is stored outside LICENSES; only the three licences
applying to shipped authored files are included there. Provider/dependency terms
and historical text provenance remain documented separately.

Invalid Green-Ampt durations and impervious fractions, and negative historical
Open-Meteo rain, are rejected explicitly. Valid physical inputs retain the same
algorithms and values. The supported native weather bundle contract is unchanged.

## Verification

The operational anchor passed 185 core tests, independent/combined installations,
real MeteoDock bundle validation, EN/DE browser checks and an analytical Itzi/GRASS
pulse. The final source passes **192 tests in 34 modules**, with zero failures, errors
or skips, including the additional boundary, pipeline and scientific-input checks. Final archives, wheel
and sdist are inspected and tested from fresh installed environments with source
copies unavailable. Exact artifacts, hashes and results are recorded in the local
release review before any publication approval.

## Scope and licences

Original software is AGPL-3.0-or-later; original standalone documentation is
CC-BY-SA-4.0; citation metadata is CC0-1.0. Dependencies and provider/project data
retain separate rights. No measurements, station records, private state, credentials,
regional team metadata or private development history are included.

Software checks do not establish calibration, observed-discharge validation or
transfer to a second real region. Green-Ampt remains rainfall preprocessing with
provisional parameters, not a continuous soil/groundwater/ET model. Multi-run maps
show static maxima/totals; synchronized multi-run UTC animation is not implemented.

A DOI has not been assigned. Zenodo is a separate manual decision; no integration,
email or external publication is performed by preparing these files.
