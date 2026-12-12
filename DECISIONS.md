# Active HyMoSim decisions

These decisions supersede naming and layout proposals in the preserved
pre-split notes (private historical notes). Scientific model choices retain
their documented provisional/implemented status.

| Decision | Consequence |
|---|---|
| Name: HyMoSim — Hydrological Monitoring and Simulation | BurgwaldHydro names the regional reference application; "Public" is not part of either product name |
| Separate core and application development | Reusable code originates here; the application depends on it and does not carry an engine copy |
| Designed for reuse | Do not claim validated portability to all catchments or universal regional parameters |
| Three responsibilities | Data integration, monitoring with station administration, and simulation remain explicit capabilities |
| Small application context | Region, source references, default cases, reference recipe, weather geometries and manual directory are explicit configuration |
| Weather-adapter scope reaffirmed | Shared meteorological upstream for multiple consumers; model-grid interpolation and hydrological execution stay in HyMoSim; MeteoDock 0.1.0 is independently released; core consumption remains limited to explicit supported products |
| Independent weather adapter | No collector/provider profile, archive-internal read, grid repair or acquisition fallback in the framework/application |
| Independent and combined installation | Each component has its own setup; pip resolves explicit dependencies; combined setup selects components explicitly; version-2 instance files persist the application independently of the shell |
| Independent scientific analysis | Processing/model execution stay in analysis; the webserver queues jobs and reads prepared artifacts |
| English source with explicit localization | Repository prose/code stay English; maintained EN/DE UI and regional manual editions share identifiers |
| Separate scientific, display and access decisions | Output intervals do not define solver steps or session expiry; public metadata is not measurement validation |
| Separate licences/credits | Own code AGPL-3.0-or-later; own standalone documentation CC-BY-SA-4.0; citation metadata CC0-1.0; provider/project data retain their rights |
| Separate citation scopes | Current core software author is Chris Reudenbach; the regional application retains its proposed joint team citation |
| Local development before publication | Software version 0.1.0; source hosting, operational deployment and tagged releases remain distinct; each transfer needs explicit operator approval |

Regional scheduling thresholds, retention choices, measurement-site scope and team
contributions are maintained by BurgwaldHydro (private regional application).
Preserve instance data/private identities and active work during migration. The
operational record is MIGRATION.md (private operational guide); do not infer a future run/service
state from a dated review.

## 0.1.0 anchor decisions

- Never infer a Burgwald date for an unconfigured core. Prepare new cases with
  explicit event bounds or an explicitly selected application's reference recipe.
- Keep the existing regional standard-day/manual format compatible; new application
  resources must be confined to that application's installation.
- Preserve the existing rainfall algorithm and numerical settings. Reject invalid
  handoffs while retaining documented GRIB packing tolerance and cumulative offsets.
- Test generic core without an ambient regional context, then test installed
  components together. Synthetic web/manual fixtures do not replace regional
  package/manual integration checks.
- Stabilize locally in isolation while a worker uses the canonical checkout.
  Record exact source/artifact identities before proposing any deployment.
- Do not use GitHub-Zenodo integration. A later manual deposit requires its own
  approval and must not invent a DOI in advance.

## Final 0.1.0 packaging

PyProj is a scientific dependency because the existing ODIM radar path transforms
coordinates with it. Full preflight checks both scientific Python environments.
Release preparation remains isolated from the operational source checkout. Source,
wheel and sdist must derive from the same curated commit; tagged publication and
asset upload require explicit approval of that exact package and destination.
