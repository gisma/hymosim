# Active HyMoSim decisions

Scientific model choices retain their documented provisional/implemented status.
Private development-history material is outside this candidate.

| Decision | Consequence |
|---|---|
| Name: HyMoSim — Hydrological Monitoring and Simulation | BurgwaldHydro names the regional reference application; "Public" is not part of either product name |
| Separate core and application development | Reusable code originates here; the application depends on it and does not carry an engine copy |
| Designed for reuse | Do not claim validated portability to all catchments or universal regional parameters |
| Three responsibilities | Data integration, monitoring with station administration, and simulation remain explicit capabilities |
| Small application context | Region, source references, default cases, reference recipe, weather geometries and manual directory are explicit configuration |
| Weather-adapter scope reaffirmed | Shared meteorological upstream for multiple consumers; model-grid interpolation and hydrological execution stay in HyMoSim; name agreed as MeteoDock and technical rename implemented; extension/coverage review precedes GitHub/Zenodo publication |
| Independent weather adapter | No collector/provider profile, archive-internal read, grid repair or acquisition fallback in the framework/application |
| Independent and combined installation | Each component has its own setup; pip resolves explicit dependencies; combined setup selects components explicitly; version-2 instance files persist the application independently of the shell |
| Independent scientific analysis | Processing/model execution stay in analysis; the webserver queues jobs and reads prepared artifacts |
| English source with explicit localization | Repository prose/code stay English; maintained EN/DE UI and regional manual editions share identifiers |
| Separate scientific, display and access decisions | Output intervals do not define solver steps or session expiry; public metadata is not measurement validation |
| Separate licences/credits | Own code AGPL-3.0-or-later; own standalone documentation CC-BY-SA-4.0; citation metadata CC0-1.0; provider/project data retain their rights |
| Separate citation scopes | Current core software author is Chris Reudenbach; the regional application retains its proposed joint team citation |
| Local development before publication | Current version 0.1.0.dev0; public 0.1.0 requires reviewed source export, metadata and data-rights boundaries |

Regional scheduling thresholds, retention choices, measurement-site scope and team
contributions are maintained by BurgwaldHydro (private regional application).
Operator-specific deployment records remain separate from reusable source documentation.
