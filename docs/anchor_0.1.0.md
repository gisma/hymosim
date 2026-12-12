# HyMoSim 0.1.0 local anchor

This version stabilizes the reusable software boundary while preserving the
scientific algorithms, configured operating policy and old result provenance. Local operational handover is a separate verified step. No push, public release
or DOI is implied. Chris Reudenbach is the sole current core software author.

## Corrected behavior

- Generic case preparation no longer selects a dated Burgwald event. Supply both
  timezone-aware five-minute-aligned bounds or an application reference event.
- Independent core web tests use explicit synthetic cases and manuals. An absent
  regional recipe/manual remains absent rather than borrowing a private checkout.
- Application recipe/manual resources cannot escape their application directory.
  New applications can select their own PDF basename. Old regional definitions work.
- Forecast handoffs reject invalid payload records, units, negative depths,
  inconsistent grids/time arrays and cumulative drops beyond declared GRIB packing
  errors. A valid nonzero initial accumulation and documented packing noise remain
  supported. Missing adapter configuration fails before launching a process.
- Standalone terrain, event-field, structure and Itzi entry points now share
  `HYMOSIM_DATA` (with the old data variable as fallback), rather than assuming a
  neighboring regional data folder.
- The public catchment overview shows the latest eligible result per catchment
  and selectable static whole-run comparisons with linked map navigation and a
  common colour scale. Only admitted catchment geometry is projected; unavailable
  layers are labelled. EN/DE overview help explains maxima, totals and run timing.
- The public model status separates the last checked weather run from the latest
  eligible model result per catchment. A below-threshold check says that it started
  no new model. Private and unfinished jobs are excluded from this summary.
- Daily forecast policy accepts valid IANA timezones without changing old defaults.

## Reproduction

Use Python 3.12 on Linux for the verified configuration; the declared minimum
remains Python 3.10, which has not been independently exercised in this review.
Install the scientific dependencies and system GDAL bindings as described in
[installation.md](installation.md). No station records are needed for unit tests.
The checked-in runner discovers every `test_*.py` module under the six core areas
and removes ambient regional/weather selection for this process. Run the full
suite, or the focused new contract regressions:

```sh
python -B scripts/check.py --report /path/to/checks.json
python -B -m unittest hymosim.test_anchor_contracts -v
```

Fresh regular wheel installations must also be checked outside the source trees:
core alone; regional application with its declared core; explicit combined
core/application/MeteoDock 0.1.0. Check generic and persisted regional instances,
authentication, selected recipe, EN/DE help/PDFs and native runtime preflight.
Never initialize these test instances over a production data or state directory.

## Scientific limits

The forecasts are recurring experimental 48-hour surface-flow simulations, not a
continuous soil/groundwater model. Green-Ampt remains rainfall preprocessing with
provisional parameters. No new calibration, hydraulic rerun or second-catchment
field validation is claimed. Existing roughness/texture/quality presets and legacy
storage names remain compatibility constraints. Output intervals, adaptive solver
steps and access-session lifetime are separate concerns.

## Operational anchor evidence

| Check | Result and limits |
|---|---|
| Generic core regression | 185 tests, 34 modules; zero failures, errors or skips; ambient application/adapter selection removed |
| Independent/common installation | Four fresh regular-package scenarios: core, MeteoDock, application with core, combined; five generic/regional instances; source copies hidden during runtime |
| Installed workspace | Actual setup, persisted context, login, allowlisted APIs and selected EN/DE manual/PDF routes passed; no production account store used |
| Released adapter | Exact MeteoDock 0.1.0 wheel SHA256 `1b8057b7219b4a3c69bc0225fddf22b5fd7df797c29c1434d02d4e0e2b1209d0` used; no source reconstruction substituted |
| Real handoff | Retained DWD ICON-D2 run 12 December 2026 09 UTC exported via MeteoDock and validated by installed HyMoSim; 193 leads, liquid-water-equivalent units, no acquisition fallback |
| Scientific runtime | Fresh scientific environment with system GIS; worker/GIS Python, R, GRASS 8.5.0 and Itzi 26.6 passed preflight |
| Analytical solver test | Separate closed flat 256-cell domain, 10 m cells, one thread; 20 mm/h for five minutes plus five dry minutes; expected 42.6666667 m3, stored 42.66592 m3, residual 0.0007467 m3; raster depth also checked |
| Public status in browser | Fresh installed wheel with synthetic response: separate weather/model issue times, below-threshold explanation, review state and live EN/DE switching; no JavaScript errors |
| Regional help | Regenerated EN/DE JSON, HTML and PDFs; 18 chapters and 46 source records; bilingual IDs, source links and artifact hashes checked separately |

The closed-domain test intentionally has no outlet flow; it tests the known input
and storage relation, not connectivity of a real catchment outlet. The real bundle
probe uses already retained public weather data and does not start collection.
The table records the operational anchor before final release packaging. The
release additionally declares/checks PyProj for ODIM radar projection and includes
two regressions for missing projection/GDAL array runtimes. See [release notes](../RELEASE_NOTES.md)
for the final package verification. The operational installation is authorized locally; its exact handover, runtime
paths and HTTP checks are recorded in a protected deployment journal. Public
source hosting and tagged publication are independent of this local handover.

Protected logs and manifests remain outside the distributable source tree.
