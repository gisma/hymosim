# Shared interfaces

Executable filesystem and request contracts are defined in this directory.

| Source | Role |
|---|---|
| [Station registry](../station_management/README.md) | Authoritative sites, hardware, deployments, source assignments and generated analysis interfaces |
| [cases.py](cases.py) | Station case paths, eligibility, review releases and holds |
| [pilot_recipe.py](pilot_recipe.py) | Itzi settings and recipe preview |
| [job_protocol.py](job_protocol.py) | Model job request, status storage and enumeration |
| [task_protocol.py](task_protocol.py) | Data-task request, commands and status storage |
| Regional reference recipe (private regional application) | Optional application-owned event/settings; absent in generic context |
| Regional replay tool (private regional application) | Requires an explicitly supplied protected real-case reference; no public fixture is bundled |

[Interfaces](interfaces.md) records implemented file formats and proposed contracts. [Modular pipeline](modular_pipeline.md) maps those contracts to the current entry points. [Landscape units](landscape_units.md) is a proposal for a future model input.
