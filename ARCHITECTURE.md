# HyMoSim architecture

HyMoSim provides reusable data integration, monitoring and simulation. The regional
application depends on the core; the core does not import regional application code.

| Area | Responsibility | Main contracts |
|---|---|---|
| `hymosim/` | Application context and service launcher | Validated version-1 JSON definition; explicit component arguments |
| `analysis/data_acquisition/` | Source-specific preparation and available observation ingest | Dataset identifiers, source records, units/time/coverage; weather adapter exports |
| `station_management/` | Authoritative sites, hardware, deployments and reviewed measurement assignments | Protected SQLite registry and generated read-only projections |
| `analysis/model_core/` | Terrain-supported catchments and prepared static cases | Case geometry, grid, input manifests and eligibility |
| `analysis/modelling/` | Forcing and small external model adapters; separate statistical/dynamic areas | Prepared inputs and model recipes; independently installed solver |
| `analysis/evaluation/` | Evaluation design and future comparison components | Do not advertise planned observed-flow validation as implemented |
| `analysis/run_control/` | Data/model queues, execution, checks and output publication | [Job](spec/job_protocol.py), [task](spec/task_protocol.py) and [case](spec/cases.py) file contracts |
| `webserver/` | Roles, job submission, status and prepared-result display | Allowlisted public readers; authenticated internal routes |
| `docs/manual/` | Reusable document renderer | Application-owned sources, figures and generated manual directory |
| `install/` | Linux instance setup and protected transfer | Separated source, bulk data and native private state |

The [three-component responsibility map](docs/component_boundaries.md) records
what belongs to the weather adapter, core and regional application, including
regional policies still embedded in core code. The scientific separation is
not yet complete.

## Application boundary

[hymosim.application](hymosim/application.py) validates identity, default case,
forecast selection, WGS84 extent, station-source references, static input mapping,
reference-event recipe, public-weather geometries and prepared manual location.
BurgwaldHydro's definition (private regional application)
contains its regional choices. These are trusted installed configuration files,
not uploaded scripts or provider collector profiles.

The [launcher](hymosim/cli.py) runs core components with the selected application
context. Scientific processing remains independently usable in `analysis/`.
Generic startup has no regional reference-day recipe and uses the labelled
`station_demo` default identifier. It does not import or acquire Burgwald records.
A synthetic alternate definition exercises selection without source changes.

The region owns scientific extensions in its own `analysis/` area. General methods
are developed here. A general executable-extension/plugin API has not been added;
ordinary regional choices use configuration and existing small file contracts.
Source/editable development and regular installed packages use the same CLI.
Packaged R/shell/static resources are resolved from the installed core root.
The [installation contract](docs/installation.md) covers independent components,
explicit combined setup and persisted application context; scientific runtime
readiness is checked separately from workspace startup.

## Independent weather adapter

**MeteoDock** (`meteodock` package/CLI) owns public weather collection, provider access, locks,
retries, archive retention, product catalog, forecast status and validated bundle
export. HyMoSim consumes those interfaces and retains validated inputs. It does
not configure collectors/provider profiles, repair provider grids, inspect internal
archive payloads or add acquisition fallbacks. See [the weather consumer guide](analysis/data_acquisition/README.md#shared-weather-archive).

## Private state and public output

The station registry is authoritative; planning files are migration evidence.
Physical sites, observation assignments and derived calculation cells are distinct.
Station management runs without a model case. Accounts own password hashes,
revocable sessions and sign-in records. Both stores require owner-only native
storage. Selected public metadata are a separate allowlisted projection, checked
against current registry/publication decisions. Public model/weather readers expose
eligible prepared artifacts, not internal records or arbitrary files.

Instance origin, credentials, data roots and thread limits are deployment settings.
The existing Burgwald migration preserves private database and lock identity;
compatibility aliases are operator-managed details described by the [installation contract](docs/installation.md).
Scientific data and private state remain outside both source repositories.

## Documentation and ownership

The core owns general interfaces, methods and its software citation. The application
owns its regional manual, team citation and interpretation. The renderer reads the
explicit application source directory; the server serves its selected prepared
manual only. English is the source language; the existing DE manual/UI editions
are explicit localization. Detailed private development and instance-migration records are outside this source candidate.
