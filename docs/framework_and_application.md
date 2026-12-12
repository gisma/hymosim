# Framework and regional application

**HyMoSim** is the reusable framework for data integration, monitoring with station
administration and modular simulation. **BurgwaldHydro** is its first regional
reference application. The software is designed for reuse in different catchments;
that is not a claim of validated transfer or universal parameter values.

| Artifact | Owns | Citation |
|---|---|---|
| HyMoSim | Reusable analysis, interfaces, registry, queue/execution, views and document renderer | [Core software](../CITATION.cff) |
| BurgwaldHydro | Regional JSON definition, source/parameter references, reference recipe, scientific extensions and manual | Regional application/team (private regional application) |
| Weather adapter | Public data acquisition, provider archive, catalog, forecast status and validated export | Independent software/version |
| Released datasets | Only data whose actual rights and release have been established | Separate dataset records |

For the detailed source-data handoff, public meteorological versus project
hydrological stations, and regional policies still in core code, use the
[three-component responsibility map](component_boundaries.md). Adapter source
status is maintained in its own [roadmap](https://github.com/gisma/meteodock/blob/main/SOURCE_ROADMAP.md).
MeteoDock 0.1.0 is released independently. Its additional on-demand station
products do not automatically become hydrological forcing products in HyMoSim.

Development repositories are separate and the dependency is application → core.
The core can run without the regional package. The application declares a versioned core dependency and supports regular wheel
installation or explicitly selected editable development; it does not copy an engine. The actual
interface is [hymosim.application](../hymosim/application.py), selected through the
[launcher](../hymosim/cli.py). See [architecture](../ARCHITECTURE.md) for fields and
module responsibilities and the regional architecture (private regional application)
for current settings and interpretation.

Keep private state and scientific data outside both source trees. Source references
are not release permissions. Application overrides must not create collectors,
provider profiles, grid-repair code or archive-internal acquisition fallbacks.
Scientific extensions remain in analysis, not web handlers.

The core anchor candidate is 0.1.0; the regional application retains its own
version. An independent second real-catchment test remains open. Local migration details are maintained
separately in development_migration.md (private operational guide).
