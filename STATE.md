# HyMoSim status

Reviewed 12 December 2026. **HyMoSim 0.1.0 is the local operational anchor**.
The reference instance switched at 12:33 UTC after idle-worker, package, regression
and browser checks. Both web and worker use the canonical application/core link;
scientific data, private-state identity, existing jobs and configured operating
policy were preserved. The public catchment overview and linked whole-run
comparison are active. No GitHub push, tagged HyMoSim release or DOI was created.
The public source repository is [github.com/gisma/hymosim](https://github.com/gisma/hymosim);
its currently hosted source is older than this local anchor. Private development
history remains separate from the curated publication candidate.

| Area | Implemented | Remaining limits |
|---|---|---|
| Components | Independent core, explicit regional context and dependency, separately installed MeteoDock, combined setup | Second real-catchment transfer; remaining legacy names and regional parameter presets |
| Weather | Catalog/status/export consumption; strict forecast time, grid, quantity and payload validation | Provider acquisition remains MeteoDock's job; not every adapter product is a core forcing |
| Monitoring | Registry, reviewed assignments, supported CSV ingest and derived stage | Field verification, additional readers, observed-discharge evaluation |
| Simulation | Itzi events, Green-Ampt preprocessing, queues, recurring experimental 48-hour forecasts | Calibration; continuous stateful soil/ET/groundwater models |
| Operation | Configurable output intervals, cores, schedules and automatic-only retention; explicit batches | No automatic scientific approval or public deployment from passing tests |
| Documentation/rights | Generic guides, application-owned EN/DE manual, sole core author Chris Reudenbach; separate code/document/data rights | Regional team and station-data release decisions remain with that application |

The anchor corrects hidden reference-event assumptions, independently exercises
generic web tests, confines application resources and strengthens bundle validation.
See [anchor checks and reproduction](docs/anchor_0.1.0.md),
[component responsibilities](docs/component_boundaries.md),
[installation](docs/installation.md) and [scientific scope](SCIENCE.md).

Protected detailed logs/artifacts are maintained outside the source repository.
Earlier reports are dated evidence, not proof for a later source tree. No GitHub
push, release, upload, Zenodo deposit or integration is authorized by local checks.
Each transfer requires approval of its concrete content, destination and visibility.
Emails and contributor invitations must not be sent automatically.
