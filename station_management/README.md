# Station hardware and deployment registry

This is Burgwald's authoritative, independently usable registry for stations, actual
sites, physical devices, dated deployments, source streams and measurement assignments.
It uses Python 3.10 or later and standard-library SQLite. An IANA timezone database
must be available for calendar-day entries, including the default `Europe/Berlin`.
No collector, Ecowitt package, model solver or webserver is required.

The operator interfaces are a command line and the local workspace's `/stations`
page, linked as **Station management** in the main workspace navigation. The page lists and searches
records, creates stations/sites/devices, edits current device metadata, records
installations and removals, completes site records, and displays deployment history.
An interactive geographic map shows planning, unverified and confirmed positions
separately. Selecting a marker opens the corresponding editable site record.
Equipment without a recorded location is listed separately and is not placed at
an inferred position. It calls the same
registry methods as the CLI; a prepared hydrological case or analysis worker is
not needed. Source streams and measurement assignments include review state, exact
validity, deployment references and stage datum geometry. The workspace network
and data-status views read this registry, as do the stage analysis and model-site
export. Offline field forms, visits, further collector adapters and observed-series
publication remain open. It does not import planned positions as confirmed deployments.


The inventory map uses small, solid 14 px circles with white device-group symbols
and distinct saturated colors. Multiple groups share a segmented circle with a
plus symbol, without increasing marker size.
Hover/selection details distinguish current recorded deployments from planned
families and show site verification; colors do not imply confirmed installations.
Classification uses explicit stream/model/kind metadata. Ended/future deployments
are excluded. Unlocated devices are not positioned, and public maps receive no
private device-group metadata.

## Interface language

The station page offers **English / Deutsch** in its header. Navigation, tables,
forms, status/review labels, map controls, validation and displayed dates use the
selected language. Switching keeps an open form and its unsaved values intact.
The preference is saved in this browser and shared with the workspace help;
otherwise the browser language is used, with English as fallback.

English remains the canonical source/API language. Translations are in
`webserver/i18n/app.en.json` and `app.de.json`; stored names, notes,
source identifiers, enum values, coordinates and timestamps are never translated.
Displayed instants retain UTC and fractional seconds; day-only entries retain
that precision. Other workspace pages retain their existing language support.

## Storage and records

Production startup uses a workspace-specific directory under
`~/.local/state/burgwaldhydro/` for the inventory and account/session databases.
Before transfer, the legacy location is `$BURGWALDHYDRO_DATA/private/stations.sqlite3`,
or `../burgwaldhydro-data/private/stations.sqlite3`. After transfer that path is a
symlink where supported; otherwise a location note replaces it. The CLI prefers
the native inventory when it exists. `XDG_STATE_HOME` can select another native
state root. A private pre-transfer database copy is retained there.
`--database` selects another path **outside the code repository**, including for
tests or field preparation. Only `init` creates a database. Existing unrelated
databases and unknown schema versions are refused without migration or overwrite.
The current schema is version 4. Use `python3 -m station_management migrate` to
explicitly upgrade a version-1, version-2 or version-3 registry, preserving its records. Reads never
silently migrate an existing database. New database files request mode `0600`; a newly created private directory requests mode
`0700`. Existing directories keep their permissions. Use the existing local OS
account and file access controls. Registry output is private operator data.

The external working-data volume ignores chmod (`0777`). Administrative files
were therefore transferred to the native user filesystem. Startup verifies
owner-only directory/file access (`0700`/`0600`) and refuses unsuitable private
storage. The operator HTTP API requires an authenticated account; the separate
public API reads only the selected metadata projection described below.

| Record | Purpose and minimum fields |
|---|---|
| `stations` | Optional organisational grouping: ID and name. |
| `sites` | Actual location: ID, name, kind and optional station ID. Kinds are measurement, storage, infrastructure or other. Coordinates may remain unknown. |
| `devices` | Physical inventory: ID, name and kind (sensor, logger, radio node, gateway or other). Manufacturer, model, serial number, custodian, condition and notes can be supplied when known. |
| `deployments` | Device at a site during a half-open interval `[start, end)`, with its own ID, recorder, source reference and installation notes. Closing a deployment records the end recorder and source separately. |

Coordinates are longitude/latitude in WGS84 (`EPSG:4326`, degrees). Supply both
coordinates and their positioning method, or leave both unknown. Optional
`accuracy_m` describes horizontal position uncertainty. Zero is an actual value;
it is never used to stand for an unknown position. Model calculation cells and
outlets are not hardware locations.

Device kind is a broad inventory role, not a closed catalogue of supported
vendors. Manufacturer and model are free text. Multiple physical devices can
share a site. A spare needs no deployment. An integrated instrument is recorded
once; recording its individual measurement channels is later work.

Device condition (`unknown`, `serviceable`, `needs_check`, `faulty`, `retired`)
describes current inventory information, not telemetry freshness or scientific
measurement quality. Current device metadata can be updated. Inventory IDs and
device kinds remain fixed. This increment has no general audit log or deletion
command; closed deployments cannot be edited through the interface. Site metadata
can be completed through **Edit site** or `update-site`. Once a known position has
deployment history it cannot be moved in place: relocation uses a new site.
Historical position/time corrections and station-group editing need a subsequent
explicit correction workflow.

Devices have an `unverified` or `confirmed` record status, separate from their
current hardware condition. Sites distinguish `planned`, `unverified` and
`confirmed`. Confirmation requires a source reference; the operator remains
responsible for checking the evidence. A planning position must be reviewed as
an actual site before a deployment can be recorded. The displayed completion
list flags missing identity checks, serial numbers, custodians, current condition
and location, plus missing site verification/position/source information. A missing
serial number does not by itself prove a device is faulty.

## Existing Burgwald evidence and permanent inventory

The named stations in the separate Ecowitt data-hub project do **not** belong to
Burgwald and are never imported by this workflow. Its software is a reference
only. Any future Burgwald Ecowitt instruments need their own Burgwald evidence.

`python3 -m station_management.import_existing --data /path/to/burgwald-data`
reports import candidates without creating a database. Add `--apply` to populate
`<data>/private/stations.sqlite3`, or pass an explicit external `--database`.
The importer reads only:

- `static/monitoring_network/planned_stations.gpkg`, requiring declared EPSG:4326;
- `observations/mikrotik/coverage.csv`, cross-checked against the corresponding
  observation file's device identifier and family.

The 11 December working-data import from `../burgwaldhydro-data` created 39
organisational stations, 40 **planned** site records and 42 **unverified historical
device references** (21 DDS75-LB and 21 PS-LB). It created no deployments. Historical
transport identifiers are not proof of distinct physical instruments, current
ownership, live operation or location. Provisional inventory IDs use `archive-`
plus the source identifier; the original identifier and archived coverage remain
in the source notes. Serial numbers, custodians and installation history are left
unknown for field completion. Planning flags for HOBO instruments do not create
physical HOBO records. The sources did not establish a gateway inventory.
One planning record has coordinates but no station number; it remains an
unnumbered site linked by source row, without an invented organisational station.

`import_records` retains the source dataset/key, target record, source path and
import time. Repeating the import preserves existing records and field edits;
it adds only previously unseen source records. A collision with an untracked
existing ID rejects and rolls back the entire import. Changed source values are
not silently applied over reviewed inventory. No mapping is inferred from numeric
device/station suffixes. The separate one-way transfer below imports legacy assignment rows.

The regular server stores edits permanently in the selected database. The
disposable preview below is a separate optional inspection tool, not the working
inventory. Operator forms use authenticated private administration; `/public`
is the separate anonymous metadata view.

## LoRaWAN and Ecowitt boundaries

LoRaWAN gateways are physical devices with their own locations/deployment history.
The registry has **no sensor-to-gateway assignment**. A sensor deployment remains
unchanged when a different gateway receives its uplinks, when multiple gateways
receive them, or when a gateway is replaced. If needed, reception paths can be
reconstructed from collector reception metadata, where retained. They do not
determine hydrological observation ownership.

Ecowitt instruments can be inventoried immediately, alongside arbitrary other
hardware. This does not yet implement Ecowitt data import or receiver/channel
configuration. Future source-specific mappings must preserve Ecowitt's verified
receiver/channel information without making a receiver mandatory for all devices.
Ecowitt's independently maintained collection and publication workflow remains
separate.

## Single source of truth and legacy transfer

Back up the registry while its webserver is stopped, then migrate an existing workspace:

```sh
python3 -m station_management migrate
python3 -m station_management.migration --data /path/to/burgwald-data
```

For an empty workspace with the original Burgwald evidence, first run
`python3 -m station_management.import_existing --data /path/to/burgwald-data --apply`.
The transfer is transactional and runs once. It preserves reviewed inventory fields,
imports complete original rows into private `source_records`, enriches site context,
creates source streams and transfers legacy assignments as **unverified**. Empty
values, zero values and extra columns remain in the original evidence. Ambiguous
site/source links abort the transfer instead of guessing. Original files remain
provenance; later edits to them do not alter the registry.

Use **Data sources** to record a collector/source identifier and its hardware.
Use **Measurement assignments** to select site, source, deployment, reference
height or probe offset in metres, barometric state and a half-open validity window.
Confirmation requires checked hardware/site records, a source reference and exact
installation times. Conflicting confirmed source windows are rejected. Day-only
installation records remain useful inventory evidence but cannot establish a
scientific observation assignment. The initial transfer creates no deployments.

Independent CLI operations are `add-stream`, `save-assignment`, `list streams` and
`list assignments`; each provides `--help`. A saved unverified row is not analysis
approval. Analysis currently supports Mikrotik DDS75-LB and PS-LB streams only;
other hardware remains fully usable in inventory without an invented data adapter.

`derive_stage.py derive` reads registry assignments directly. `init` exports a
read-only interface, as does `python3 -m station_management.projections --data PATH`.
`--kind model_sites` exports the selected georeferenced measurement sites used by
model delineation. Files live in `exports/` beside the private registry. They are
outputs, never independent editable authorities. One model reference site can be
selected per organisational station. Calculation cells remain derived positions.

The workspace checks stage input revisions against current bindings and observation
file size/modification time. Stale results are withheld; rerunning removes site
outputs that no longer have accepted observations. Changes to model-reference
coordinates block use of the former regional model geometry until it is rebuilt.
Transfer evidence and source audit (private historical evidence; see the documentation archive)

## Times and changes

Use exact ISO timestamps with an explicit UTC offset when known. They are
normalised to UTC, retaining up to microsecond precision. Naive timestamps,
invalid dates/offsets and fractions longer than six digits are rejected. Calendar
dates remain dates, with `start_precision`/`end_precision` equal to `day` and an
explicit `date_timezone` (default `Europe/Berlin`). Each bound retains its own
precision.

For **inventory conflict checks only**, a date is represented by midnight in
its recorded timezone, accounting for daylight saving time. The stored
`start_utc`/`end_utc` fields are those comparison boundaries. They do not establish
an exact intraday installation/removal time. Day-only bounds must be resolved or
their uncertainty explicitly handled before assigning observations near a change;
confirmed measurement assignments therefore require exact deployment bounds.

One physical device cannot have overlapping deployments. Different devices may
operate concurrently at one site; this does not select a primary measurement
series. The writer acquires a SQLite write lock before checking an interval and
inserting it. Adjacent intervals are valid. To move a device, close its previous
deployment and create a new one at the new site. To replace it, also use the new
physical device ID. Keep old site and deployment records. Recording a closure
and creating the next deployment are two explicit operations.

## Web forms and disposable preview

On a running current workspace, open `http://127.0.0.1:8765/stations` (the current
dedicated working instance uses port 8767). Production startup prepares private
native storage and accounts. An empty inventory can also be created explicitly
through the authenticated operator page or CLI.
Forms and CLI use the same records when their data directories match. The local
HTTP interface is private operator administration, not the public-data interface.
It uses session, role, CSRF, JSON and configured-origin request checks. Restart
the webserver after loading these server changes; the model worker need not restart.

To inspect and try the forms without entering real hardware:

```sh
python3 -B -m webserver.station_preview --port 8766
```

Open `http://127.0.0.1:8766/stations`. This separate loopback server creates a new
temporary registry containing five explicitly synthetic devices, four sites and
example deployment history. A persistent banner labels it as a preview. Edits
survive reloads while that process runs; stopping it removes the temporary data.
It leaves the normal workspace, analysis worker and real inventory untouched.
The preview account is `synthetic-admin` with password
`synthetic-preview-only-password`; these are explicitly public synthetic test
credentials, never used for the real workspace. No live receivers or real
measurements are used.

## Accounts and public metadata

Production startup creates the first `admin` account only if the account store is
empty. Its random temporary password is written to the owner-only
`initial-admin-password.txt` in the native workspace directory; it is never
printed in logs or exposed through HTTP. The first login requires a new password,
and the bootstrap file is removed after that change. Password reset is available
to the OS owner with `python3 -m station_management.accounts --data /path/to/data username`;
the new temporary password is entered through the terminal prompt.

| Role | Access |
|---|---|
| Administrator | Internal reads/edits/jobs, catchment releases, account management and public selection. |
| Operator | Internal reads, inventory edits and job requests; no account or publication administration. |
| Viewer | Trusted internal read-only access. |
| Anonymous | Only `/public` and `/api/public/stations`, plus their static assets. |

All existing internal monitoring, job and download endpoints enforce these
boundaries. Public users cannot obtain the internal registry by calling a
different API. Accounts can be disabled or have their roles/passwords changed in
**User accounts**; the last active administrator cannot be disabled/demoted.
Sessions expire after eight hours. Password changes, resets and account disabling
invalidate previous sessions. Cookies are HttpOnly and SameSite=Strict; writes
also require a session CSRF token. Password forms use POST even without JavaScript.
The backend remains loopback HTTP behind the HTTPS tunnel. The exact configured
HTTPS origin is accepted for all roles; its authentication cookies also use Secure.
Use `--public-origin`, `BURGWALDHYDRO_PUBLIC_ORIGIN`, or the owner-only
`public-origin.txt` beside the registry. Proxy headers do not expand this allowlist.

Administrators can edit roles, active status and passwords, and delete accounts
through `/accounts`. Deletion ends all sessions; the last active administrator is
protected. Recorded sign-in history remains available, including deleted users.
A username with recorded logins cannot be reassigned to a new account.

The administrator-only **Sign-in monitor** at `/accounts#login-monitor` lists
successful logins, their time and role at that moment. Password-change session
renewals are labelled separately. Filter by user, refresh for the latest entries,
or load older entries. Times display in Europe/Berlin with UTC values retained in
the API. The account list shows the latest recorded sign-in.

Private account schema 2 stores this history from activation onwards. Existing
accounts/password hashes/sessions are preserved by migration; earlier logins are
not reconstructed. No password, session/CSRF token, IP or browser fingerprint is
stored in these events. Operators, viewers and anonymous users cannot read them.

Administrators select **Public settings** on a site: a stable public ID, public
name, publication flag and separate coordinate-release flag. Every site is private
by default. The exporter creates `published/stations/catalog.json` containing only
`id`, `name`, `status` and, when selected, `longitude`/`latitude`. No internal site or
device IDs, serials, custodians, notes, source paths or raw uplinks are included.
The public API checks the output against the current allowed projection and does
not serve stale/tampered output or withdrawn selections. Web edits refresh the
selected projection. After CLI edits, refresh it with
`python3 -m station_management.publication --data /path/to/data`.

The account/session lifecycle follows the reviewed KlimaCheck reference
`web/klimacheck_web/zugaenge.py` (SHA-256
`5cfab3d45f210bc9b682c4f20c3ee0c3021062744fe103365feb471a28b17cb2`).
No KlimaCheck code or runtime dependency is copied. Passwords use salted
PBKDF2-HMAC-SHA256 with 600,000 iterations; opaque random session tokens are stored
only as hashes. [Password-storage reference](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html).

## Commands

Run commands from the repository root. Place `--database PATH` before the command
to select a separate registry. `python3 -m station_management --help` and each
command's `--help` describe the available fields. Results are internal JSON;
errors return exit status 2. They are not a public station-data export.

The following is an entirely **synthetic example**. It creates no real station
or hardware record. Use an empty disposable directory outside the repository:

```sh
python3 -m station_management --database /tmp/burgwald-synthetic/private/stations.sqlite3 init
python3 -m station_management --database /tmp/burgwald-synthetic/private/stations.sqlite3 add-station \
  --id synthetic-station --name "Synthetic station"
python3 -m station_management --database /tmp/burgwald-synthetic/private/stations.sqlite3 add-site \
  --id synthetic-site --station-id synthetic-station --name "Synthetic site"
python3 -m station_management --database /tmp/burgwald-synthetic/private/stations.sqlite3 add-device \
  --id synthetic-logger --name "Synthetic logger" --kind logger
python3 -m station_management --database /tmp/burgwald-synthetic/private/stations.sqlite3 deploy \
  --id synthetic-deployment --device-id synthetic-logger --site-id synthetic-site \
  --start 2026-12-01T10:00:00Z --recorded-by synthetic-operator \
  --source "Synthetic field record"
python3 -m station_management --database /tmp/burgwald-synthetic/private/stations.sqlite3 close-deployment \
  synthetic-deployment --end 2026-12-02T10:00:00Z --recorded-by synthetic-operator \
  --source "Synthetic removal record"
python3 -m station_management --database /tmp/burgwald-synthetic/private/stations.sqlite3 update-device \
  synthetic-logger --condition needs_check
python3 -m station_management --database /tmp/burgwald-synthetic/private/stations.sqlite3 list deployments
python3 -m station_management --database /tmp/burgwald-synthetic/private/stations.sqlite3 show devices synthetic-logger
```

## Ecowitt design reference

The independently maintained Ecowitt survey workflow was used as a design
reference for explicit station/device selection and reviewed assignments.
It is not a runtime dependency. Detailed development review records are retained
outside this candidate. See the [scientific scope](../SCIENCE.md) and original
source attribution for the distinction between design reference and reused code.
