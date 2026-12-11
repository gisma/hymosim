# Modular pipeline

The first design from 28 November 2026 proposed a path from source retrieval through observations, forcing, modelling and evaluation. This page maps that design to the current code. Formats are described in [interfaces.md](interfaces.md).

| Module | Executable scope | Planned extension |
|---|---|---|
| M0 · Static inputs | Terrain and inventory acquisition, D8 delineation, station domains and a separate tributary-domain tool. | Connect tributary domains, resolution branches and field cross-sections to model jobs. [Static core](../analysis/model_core/README.md) |
| M1 · Acquisition | Provider-specific products and byte copies of device CSVs. Local hourly ICON month validation and archive mirror commands. | Commission a persistent relay and a scheduled import, record available intervals and settle the daily meteorology inputs. [Acquisition](../analysis/data_acquisition/README.md) |
| M2 · Observations | Normalised per-device files, assignment template and stage series for supported sensors. | Validate assignment histories and publication, handle unsupported sensors where needed, import gaugings and apply ratings. [Monitoring](../analysis/data_acquisition/monitoring_network/README.md) |
| M3 · Per-outlet forcing | The Itzi event branch builds rain on the station case grid. It lives alongside this proposed interface. | Aggregate hourly or daily meteorological variables by outlet, apply recorded fallbacks and compute PET. [Forcing contract](interfaces.md#m3--forcing-per-outlet-contract) |
| M4 · Model runs | An Itzi adapter reads case and event files and posts status and results under `jobs/<id>/`. | Add a continuous-model adapter, explicit warm-up and a shared per-outlet model result. [Run control](../analysis/run_control/README.md) |
| M5 · Evaluation | The web workspace compares simulated runs. | Compare like variables at matched sections and UTC intervals against quality-controlled observed series. [Evaluation contract](interfaces.md#m5--evaluation-contract) |

Monitoring and rainfall preparation are presently separate branches. Observation stage does not enter the Itzi recipe. The event builder reads source-specific inputs and case-grid layers and the worker reads those event outputs. The ordered M1–M5 per-outlet chain describes a continuous-model target. It is not the current data route. Source code audit (private historical evidence; see the documentation archive)

The working proposal is hourly integration at Fischbach 114, with a separate daily Niederwetter reference once a long observed series and daily forcing are available. The project still needs to agree the PET method and coverage criteria, assign observation series to sites with documented instrument clocks and geometry, and decide how to use daily meteorology sources. [Model decisions](../DECISIONS.md) · [Commissioning work](../STATE.md)
