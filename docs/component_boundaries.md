# Weather adapter, HyMoSim and regional application boundaries

Reviewed with the project lead on 11 December 2026. The agreed upstream is a
**MeteoDock — Meteorological data acquisition, validation and delivery**, a
shared meteorological adapter for multiple consumers. Repository, Python package
and CLI use `meteodock`. The old `icond2arch` command remains a compatibility
alias; provider/product identifiers stay stable. See the adapter
[migration record](https://github.com/gisma/meteodock/blob/main/MIGRATION.md).

| Responsibility | Weather adapter | HyMoSim core | BurgwaldHydro application |
|---|---|---|---|
| Provider retrieval, archives, collection schedules, locks/retries | Owns | Calls supported interface only | Selects desired sources/region |
| Source decoding, native-grid subset, source checks/provenance | Owns | Verifies exported input meets calculation needs | Specifies appropriate products/coverage |
| Catalog, product status and portable bundles | Publishes; status currently product-specific | Reads/validates and retains inputs | Selects source/run/region through core |
| Station precipitation interpolation, radar/ICON mapping to model grid | Supplies native data/flags | Implements nearest/IDW/kriging, radar remapping and triangle mapping | Chooses method and scientific acceptance policy |
| Catchment means, temporal forcing, infiltration, Itzi execution | No | Implements | Chooses cases, recipe, parameters and interpretation |
| Hydrological stations, sites, instruments, deployments, project measurements | No; public weather stations are a separate source product | Registry, available ingest, reviewed assignments and derived quantities | Fieldwork, actual bindings, review and release decisions |
| Terrain/soil/land-cover preparation | Outside this weather adapter | Existing geodata and case-processing workflows | Regional source selection, scientific assumptions and parameter justification |
| Hydrological schedule, worker threads, retention and result views | Weather collection is separate | Implements controls, queue and views | Regional operating choices and review |
| Documentation and citation | Own contracts/semantics/software citation | General methods/interfaces/software citation and renderer | Regional manual, source use, team credit and interpretation |

```mermaid
flowchart LR
    S[Weather providers] --> A[Independent weather adapter]
    A -->|Catalog, status, validated bundles| H[HyMoSim core]
    A -->|Same export contract| O[Other consumers]
    B[BurgwaldHydro application] -->|Region, sources, cases, scientific choices| H
    H --> R[Prepared model inputs and results]
```

The application depends on the core; the core does not import BurgwaldHydro.
The adapter imports neither. A configured CLI/archive connection does not transfer
collector ownership to the consumer. `ensure-observations` explicitly asks the
adapter to acquire missing coverage and needs archive write access. It is not a
read-only catalog/export query. Native-weather subsetting is distinct from
interpolation onto a hydrological model grid.

## What the present separation actually achieves

The separate repositories, JSON application context, independent/combined setups,
source/wheel launchers and independent adapter exist. Some scientific/operating choices remain embedded
in core code. A claim that every regional assumption has already moved into
the application would be incorrect.

| Remaining coupling | Current evidence | Intended responsibility |
|---|---|---|
| DWD quality/station-count policy | `analysis/data_acquisition/precipitation/event_fields.py`: `MIN_QUALITY = 2`, `MIN_EVENT_STATIONS = 3` | Core implements checks; application/recipe explicitly selects justified acceptance criteria |
| Reference event (resolved in 0.1.0) | `prepare_case.py` requires explicit bounds or the selected application recipe; no generic regional fallback | Application chooses its reference event; existing prepared cases remain reusable |
| Forecast operating policy | `analysis/run_control/operational.py`: `DEFAULT_POLICY`, configurable IANA timezone and provisional heavy-rain threshold defaults | Core implements scheduling; regional/deployment configuration chooses policy |
| Roughness and soil presets | `analysis/modelling/dynamic/itzi/prepare.py`: `MANNING`; `green_ampt.py`: texture tables and regional soil translation | Versioned general reference presets may stay in core; application selects/justifies regional mappings and overrides |
| Legacy connection names/cache | `shared_weather.py`: canonical `METEODOCK_ARCHIVE` / `METEODOCK_CLI` with former `BURGWALDHYDRO_METEO_*` fallbacks; adapter's optional `--cached-from` legacy layout | Connection naming migrated; legacy cache import format remains explicit work |

The 0.1.0 anchor removes implicit event/data-path assumptions while preserving numerical methods and existing configured policies. Extraction must keep
existing recipes reproducible and be agreed before code changes. A reusable
reference table is not automatically regional code; scientific ownership is about
selection and justification as well as file location.

## Products and plans

MeteoDock 0.1.0 additionally supplies direct on-demand DWD station access and a local
GUI. Nineteen registered CDC families do not imply live acceptance of every family
or a new hydrological forcing recipe. Existing adapter products include ICON-D2 short-lead fields and full deterministic
48 h precipitation, RADOLAN YW/RW and RS_05 station precipitation. RW is not a
regular Burgwald hydraulic event recipe. Existing Open-Meteo monthly files are
readable by the consumer, but Open-Meteo is not a registered adapter connector.
PAMORE, Rebase, Open-Meteo bulk, ICON-DREAM-EU, ensembles and Radar RV remain
planned/reviewed sources, with individual evidence and coverage gaps.

The canonical source implementation/roadmap is owned by the adapter:
[architecture](https://github.com/gisma/meteodock/blob/main/ARCHITECTURE.md),
[semantics](https://github.com/gisma/meteodock/blob/main/SCIENCE.md),
[source roadmap](https://github.com/gisma/meteodock/blob/main/SOURCE_ROADMAP.md).
This prevents a regional source wishlist becoming an accidental claim of core
or adapter implementation. MeteoDock v0.1.0 is independently released. Core source
hosting includes the operational HyMoSim 0.1.0 anchor. Release artifacts and the
version tag are prepared separately; consult the GitHub release record for publication.
A later manual Zenodo deposit needs separate approval; integration is not authorized.
