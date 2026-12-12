# HyMoSim

**Hydrological Monitoring and Simulation · Version 0.1.0**

HyMoSim connects environmental data, monitoring networks and hydrological models.
It is designed for reuse in different catchments; BurgwaldHydro is its first,
separately maintained regional application. Reuse does not establish parameter
validity or field validation in a new catchment.

| Capability | Implemented scope |
|---|---|
| Data integration | MeteoDock catalog/status/bundles; station/radar/ICON precipitation preparation, interpolation and provenance |
| Monitoring | Station/site/device/deployment registry, reviewed assignments, supported CSV ingest and derived stage |
| Simulation | Itzi events and recurring experimental 48-hour forecasts, Green-Ampt preprocessing, queues, budgets and result views |
| Presentation | Public/private projections, rainfall/loss totals, bilingual help, catchment overview and linked static comparisons |

## Install and start

Linux and Python >= 3.10 are required; verification uses Python 3.12. Download the
reviewed versioned wheel from the project's [releases](https://github.com/gisma/hymosim/releases)
or build from a source archive. The project is not published to a Python package index.

```sh
python3 -m venv /path/to/environment
/path/to/environment/bin/python -m pip install ./hymosim-0.1.0-py3-none-any.whl
/path/to/environment/bin/hymosim info
/path/to/environment/bin/hymosim install --config /path/to/config/instance.json setup \
  --profile workspace --data /path/to/data --state-home /path/to/private-state \
  --services none
```

This selects no regional recipe, weather archive or automatic collection/model job.
For source setup, use `bash scripts/install.sh --venv /path/to/environment`.
The scientific profile additionally requires the `science` Python extra, system
GDAL/R dependencies, the separately installed GRASS/Itzi runtime and prepared inputs.
PyProj is included for ODIM radar projection. Follow the
[installation contract](docs/installation.md) rather than treating workspace startup
as proof that a scientific model is ready.

HyMoSim starts without MeteoDock or a regional application. Meteorological acquisition
requires an explicit MeteoDock CLI/archive connection. The application supplies its
identity, cases, reference recipes and prepared manual; no engine copy is required.
Optional combined setup selects components explicitly. Keep bulk data and private
operational state outside source and package directories.

## Scope and evidence

Recurring experimental 48-hour forecasts are implemented. Long-term stateful
GR5H/CMF/HBV-light models, continuous soil/groundwater/ET accounting, calibrated
observed-discharge evaluation and synchronized multi-run time animation remain open.
Some legacy names and regional parameter presets remain compatibility constraints.

See [release notes](RELEASE_NOTES.md), [architecture](ARCHITECTURE.md),
[scientific assumptions](SCIENCE.md), [status](STATE.md),
[documentation index](docs/README.md) and [operational anchor checks](docs/anchor_0.1.0.md).
The regional application owns its scientific manual and EN/DE PDFs; these are not
bundled as a generic core manual. MeteoDock remains independently versioned.

## Licences and citation

Original software: **AGPL-3.0-or-later**. Original standalone documentation/figures:
**CC-BY-SA-4.0**. Citation metadata: **CC0-1.0**. Provider data, dependencies and
project station records retain separate rights; no station-data grant is made.

Chris Reudenbach is the sole current core software author. Use [CITATION.cff](CITATION.cff)
and [CREDITS.md](CREDITS.md); cite applications, adapter, solver and datasets separately
when used. No DOI has been assigned. See [licence scope](LICENSING.md),
[data rights](DATA_LICENSES.md) and [third-party notices](THIRD_PARTY_NOTICES.md).
