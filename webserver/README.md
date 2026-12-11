# HyMoSim web workspace

The server serves the workspace at `http://127.0.0.1:8765/` (default port). It reads prepared outputs and queues requests. The separate analysis worker runs data tasks and Itzi. The old single-case `/viewer` page is archived. [HTTP server](server.py) · [Worker](../analysis/run_control/worker.py)

## Account administration and sign-in monitor

Administrators use `/accounts` to add, edit and delete accounts. Role, activation
and password changes apply immediately; deletion revokes all sessions and preserves
recorded sign-in history. The last active administrator cannot be removed.
`/accounts#login-monitor` provides user filtering, last sign-in, older entries and
Europe/Berlin timestamps. The protected API is `/api/accounts/activity`; account
writes include `/api/accounts/delete` and require administrator role plus CSRF.

Account storage schema 2 starts recording successful sign-ins at activation.
Password-change session renewal is labelled separately. Earlier logins were not
recorded and are not invented. The native account store was privately backed up
and upgraded while preserving accounts and sessions.

## HTTPS tunnel access

The backend remains bound to loopback. Its login and write checks accept local
origins plus one explicitly configured HTTPS origin for **all** account roles.
For this workspace the origin is `https://burgwaldhydro.spatialmodeling.org`.
Authentication, current account roles and CSRF checks still apply; the origin does
not grant access by itself. HTTPS-origin authentication cookies add `Secure` to
`HttpOnly; SameSite=Strict`. Direct local HTTP login continues to work.

Configure with `--public-origin https://workspace.example.org`, the
`BURGWALDHYDRO_PUBLIC_ORIGIN` environment variable, or `public-origin.txt` beside
the private native registry (one HTTPS origin, owner-only file). CLI/environment
configuration takes priority over that file. No wildcard or forwarded-host/proto
header can add trusted origins. The working instance has the native file so this
setting survives normal restarts. No Cloudflare configuration or user credentials
were changed.

## Station hardware forms

All pages share an EN/DE selector and one text library. English is the default. The stored choice applies to public stations, weather and model results, authentication, workspace, station management, accounts and help. Open-form values and registry records remain unchanged. [Catalogs and contributor rules](i18n/README.md)

The main workspace reads site definitions, physical positions and deployments from the same registry. Calculation cells/catchments remain model products. Network site details link directly to their editable registry record. Changing a model reference position marks former regional model geometry outdated; stage metadata/input changes invalidate stage display. The checked working instance uses port 8767 (the commands below default to 8765).

Open **Station management** in the main navigation or visit `http://127.0.0.1:8765/stations`.
This separate local page reads and edits the independent station registry under
the native owner-only user state directory (the legacy data-directory path is
retained as an alias where supported). It supports station/site/device creation,
device metadata and condition updates, installation/removal records, search and
deployment history. The interactive map offers marker selection, pan and zoom,
and distinguishes planned, unverified and confirmed site positions. **Edit site**
completes position metadata and verification; hardware without an assigned
location is listed separately. It works before hydrological cases are prepared and without
the analysis worker. Sign in at `/login`; production startup prepares accounts and
private storage. Source streams, measurement assignments, reference geometry and validity are edited in this registry. Offline/QField forms, visits, further source adapters and observed-series publication remain open. The existing-data importer
has populated the permanent Burgwald registry with historical device references
and explicitly planned locations; see the registry guide for source boundaries.

For a disposable preview, run `python3 -B -m webserver.station_preview --port 8766`
and open `http://127.0.0.1:8766/stations`. Five example devices and their sites are
explicitly synthetic. Edits remain in that temporary preview until it stops.
The regular workspace and real inventory are unaffected. [Registry guide](../station_management/README.md)

The internal routes are `GET /api/stations` and JSON POSTs under `/api/stations/`
for `init`, `add-station`, `add-site`, `add-device`, `update-device`, `deploy` and
`close-deployment`, plus `update-site`, `add-stream` and `save-assignment`. They call the registry directly and do not queue scientific
jobs. Session, role, CSRF, configured-origin and JSON checks apply. These are private
administration routes, not a public station-data service.

Administrators manage accounts at `/accounts` and choose **Public settings** on a
site. Operators can edit and queue work; internal viewers can only read. Anonymous
visitors see `/public` and its allowlisted `/api/public/stations` response. Every
site starts private; coordinate release is separate. The same access boundary
protects the existing monitoring, job and download APIs. The first administrator's
temporary password is in the owner-only native state directory and must be changed
before use. [Account/storage details](../station_management/README.md#accounts-and-public-metadata)

## Public weather and model results

- [Weather in English](https://burgwaldhydro.spatialmodeling.org/weather?lang=en) and
  [Wetteransicht auf Deutsch](https://burgwaldhydro.spatialmodeling.org/weather?lang=de)
  show the latest complete 48-hour DWD run, recent run completeness and the two
  retained ZIPs. The charts show 15-minute gross precipitation and running totals
  for Rotes Wasser (101) and Bentreff (`t108`), weighted by native grid-cell
  overlap. Use the slider to inspect each interval in UTC. The public status
  endpoint `/api/public/weather/icon-d2` links to the ZIP and run-specific
  `series` JSON. A newer incomplete run is listed separately and a stale
  forecast is flagged.
- [Current model forecast](https://burgwaldhydro.spatialmodeling.org/models?view=forecast)
  shows the latest eligible result within its validity window for each case.
  [Past calculations](https://burgwaldhydro.spatialmodeling.org/models?view=history)
  shows other published runs. The workflow status describes Burgwald processing.
  Operational Itzï runs use spatial Green–Ampt infiltration based on provisional
  soil and land-cover parameters. Use the parameter map when available. Model
  outputs are experimental. Internal jobs and data management require sign-in.

The shared archive's systemd timer retrieves DWD data. The separate Burgwald
scheduler prepares validated inputs and queues Itzï jobs. [Run-control guide](../analysis/run_control/README.md#operational-48-hour-forecast).

## Workspace controls

| Tab | What the code supports |
|---|---|
| Catchment | Displays station-based delineation candidates and their flags. An eligible case can be prepared from the table. The ready state checks for a case manifest and a viewer grid. |
| Rainfall events | Prepares a selected past event of up to three days on the case grid. The shared archive retrieves missing DWD station and RADOLAN YW windows on demand. Local mode offers the fetch option. DWD station methods are nearest, IDW, ordinary kriging and kriging with elevation drift. RADOLAN YW offers nearest and bilinear. Both ICON-D2 sources use triangle assignment. Products can be mapped or compared by catchment hyetographs and cumulative depth, with station holdout metrics when available. |
| Set up a run | Chooses a synthetic pulse or a prepared event product. Prepared rainfall products load when this tab opens. Event settings include a window within the product, field or catchment-mean rain, spatial Green-Ampt or constant infiltration and maximum time step. Green-Ampt uses the rainfall field per cell; the synthetic control keeps zero infiltration. The direct link is `/#simulate`. **View infiltration maps** opens three explained parameter maps below the setup form, using saved product parameters for the same catchment. The displayed dataset ID identifies this preview; each new run stores its own parameters. Recipe preview checks the interval table and reports its rain amount. The worker performs the input and execution checks. |
| Runs and results | Shows job status, available logs and result layers, the model water budget, rainfall and simulated outlet discharge. Completed artifacts can be opened where the corresponding data files exist. A selected cell can show simulated depth and edge-derived throughflow. Stop requests are handled during solver execution. |
| Compare runs | Overlays simulated runs on an elapsed clock and shows warnings for different cases and settings. |
| Monitoring network | Shows registry sites at their own WGS84 coordinates and displays hardware/deployments, available source series and current derived stage. Model calculation cells remain separate. Device charts use QC flags. Stage charts plot the values without applying their barometric flags. |
| Data status | Summarises registry counts, outstanding assignments, stage consistency, coverage records and queue state. Links to the authoritative station forms and offers tasks to fetch Mikrotik observations, export registry assignments and derive stage. Local weather mode offers native ICON-D2 sync for the current local day and the preceding three days. Shared mode shows whether the configured directory exists and offers a catalogue check for three event product IDs. Coverage is checked when preparing an event. When enabled, the operational forecast task reads the latest complete archive bundle. |

[Workspace HTML](static/workspace.html) · [Browser behaviour](static/workspace.js) · [Task definitions](../spec/task_protocol.py) · [Monitoring and coverage readers](monitoring.py)

A reference day exists only when supplied by the selected application.
For BurgwaldHydro, the **standard day** uses 8 October 2026. **Prepare rainfall products** queues radar nearest and station ordinary kriging for the selected case from 04:25 to 10:25 UTC. It uses stored local inputs or requests bundles from the configured shared archive. **Run Itzi standard day** uses the radar product from 05:10 to 07:10 UTC with zero infiltration and a maximum solver step of 0.25 s. In shared mode the run prefers the unversioned radar product when present. Otherwise it selects the matching archive product with the most recently modified manifest. Compatible historical LISFLOOD-FP runs are available through the result readers. Application reference day (private regional application) · [Product selection](server.py#L28) · [Result readers](monitoring.py)

Use the **i** buttons beside inputs and workflow actions to open help. Comparison
checkboxes share help in the column heading. Rainfall-method help follows the
selected source and method. **Workflow overview** links to simulation and
monitoring tabs. The common **Language** selector changes both the interface and
help. Text and diagram labels come from the same application catalogs:
[English](i18n/app.en.json) and [German](i18n/app.de.json).

The HTTP routes include `GET /api/events`, `GET /api/event/<event>/<product>[/frame/<i>]`, `GET /api/grid`, `GET /api/jobs`, `GET /api/runs/<id>/{maxdepth,outlet,point}`, `POST /api/recipe/check`, `POST /api/jobs`, `POST /api/tasks` and `POST /api/standard-day`. Case-specific reads accept `?case=station_<id>`. Commands use JSON requests. [API implementation](server.py)

## Spatial infiltration: controls, maps and help

Open `/#simulate` after sign-in, choose a dated rainfall product for the selected
catchment, then **Itzï settings → Infiltration → Spatial Green-Ampt**. The tab
loads products directly; visiting step 2 first is no longer required. With only
the synthetic test pulse, the method is disabled and the note explains how to
prepare rainfall in step 2.

**View infiltration maps** scrolls to the three cards below the form. Their
information buttons explain conductivity, suction × initial moisture deficit
and impervious fraction. The method help contains a source-to-effective-rain
schematic. The help includes clickable provider references; the table below the
maps records saved source names, texture proxies, gap counts and assumptions.
English and German use the same catalog and preserve the selected inputs.

The preview tries the selected product, then the newest saved parameter metadata
of that same catchment, checking the hydraulic grid and expected units. Its
visible product ID identifies the saved dataset; frame requests use that exact
ID. No model job is needed to inspect an existing product. The preview does not
search standalone run-result directories. New ordinary runs derive their own
parameters; a preview does not validate field performance or guarantee inputs.

The internal read API is `GET /api/infiltration?case=<case>&product=<preferred>`
and `GET /api/infiltration/<key>?case=<case>&product=<returned-product>`. The
three keys are `saturated_conductivity`, `suction_deficit` and
`impervious_fraction`. Anonymous requests require sign-in (401). Missing saved
maps are reported explicitly. The existing result reader offers run-specific
parameter layers and a table under **4 · Runs and results**.

[Complete concrete workflow, source provenance, parameter lookups, rainfall
integration, ordinary/forecast differences and correction history](../docs/green_ampt_workflow.md)
· Regional workflow figure (private regional application).

## Start the local services

Use the selected application launcher for regional operation; see
BurgwaldHydro operations (private regional application). Use the selected instance installer for service management.
They are not installed core commands. Do not launch an extra worker against the
live migrated queue.

Generic core entry points remain `python -m hymosim web --data /path/to/data` and
`python -m hymosim worker --data /path/to/data --watch`. Select an application with
`--application /path/to/application.json` before the component, or use its launcher.
Station administration does not require a model case. Science dependencies and
separately installed GRASS/Itzi binaries are required for relevant processing.

## Consolidated documentation and PDF help

The header's **Documentation and help** link opens authenticated `/help` with
grouped application-owned chapters, search, stable source anchors and a PDF download in the
selected English/German language. Contextual field help links into the same
chapters. The app reads locally built chapter JSON; the two PDFs and standalone
HTML come from those same maintained texts and the maintained data/literature/software source catalog.
Fixed `/manual/en.*` and `/manual/de.*` routes expose only the prepared
JSON/HTML/PDF editions. [Build instructions and scope](../docs/manual/README.md).

## Forecast settings and large result map

Administrators open **Forecast settings** (`/settings`) from the account
navigation. `/api/operations/forecast` reads/writes only the validated operating
profile and requires administrator access; writes also require origin and CSRF
checks and a matching revision. It controls threads for new Itzi processes,
automation on/off, daily local hour, rain-trigger settings and automatic-job
retention. Saving neither starts a model nor stops queued/running work.

The public result page puts the large map above the hydrographs and budget. The
Layers menu adds an optional soil background with a separate legend and opacity;
full saved soil metadata are expandable below. Rainfall layers distinguish gross
from effective interval sums; whole-run water amounts remain static. The
15/30/60/1440-minute display control never changes the solver. All aggregation and
retention work stays in `analysis/`; readers expose prepared, allowlisted data.

Optional case selection in `/settings` preserves the current list until Save.
All-prepared and all-eligible are form actions; prepare/compute/both is an explicit
one-off data task. Check Data status for preparation and Runs for queued models.
The current scope is measurement-site catchments, not tributary-mouth domains.
The public model guide adds a four-stage infographic, direct map-switch buttons
and eight basic explanations with optional scientific detail and sources.
These curated texts are maintained under `help.public_model` in both catalogs;
`model-help.js` reads no internal account/station data and submits no jobs.
