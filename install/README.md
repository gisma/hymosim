# Linux installation and encrypted workspace transfer

Run these commands from the HyMoSim core checkout on the target machine. Python
3.10 or newer is required. Debian/Ubuntu package installation is supported;
other Linux distributions require equivalent packages supplied by the operator.
No Windows or macOS installation is provided.

The workflow follows the local KlimaCheck installer: inspect a plan, set up
dependencies and paths, prepare/start the selected instance's user services, then
check it. No KlimaCheck application code or data are imported.

## Generic core installation

The installer manages a core instance; it does not automatically select or install
a regional application definition. For BurgwaldHydro, use its separate
operations guide (private regional application). Legacy instance/service and
environment keys retain their `burgwaldhydro` spelling for compatibility. Do not
rerun setup against the live relocated instance or overwrite its prepared units.

## New installation

~~~bash
bash install/install.sh plan --data "$HOME/burgwaldhydro-data"
bash install/install.sh setup --data "$HOME/burgwaldhydro-data" \
  --system-packages --prepare-itzi --services prepare
bash install/install.sh check
bash install/install.sh service start
~~~

The default **full** profile includes the web workspace, station administration,
analysis worker, R/GDAL dependencies and the existing Itzi adapter. Itzi setup
requires an existing conda, mamba or micromamba installation; for example
[Miniforge](https://github.com/conda-forge/miniforge). It reuses the case runtime
recipe in analysis/modelling/dynamic/itzi/setup_env.sh (Itzi 26.6, GRASS 8.5,
Python 3.12). These are project runtime versions, not a claim about latest
releases. The --prepare-itzi option downloads packages; --system-packages invokes
sudo apt-get when needed. Neither happens during a plan.

For station administration and prepared-output viewing alone:

~~~bash
bash install/install.sh setup --profile workspace \
  --data "$HOME/burgwaldhydro-data" --system-packages --services prepare
~~~

This smaller profile does not start a scientific worker. A full installation
does not supply missing scientific input data, external collectors, shared
weather archives, or adapters for planned models. Empty installations can manage
stations; calculations require the appropriate imported/prepared data.

Settings are stored in owner-only
~/.config/burgwaldhydro/installation.json. Use --config /absolute/file.json
**before** the command for a second installation. The info command shows paths
and the local URL without secret values. The run web and run worker commands run
in the foreground. With --services none no service files are written.
The service prepare command writes units without starting them;
service start/stop/status address only these units.
No other Python processes are killed. Stopping a worker with a running model
job is refused. User services at boot require a working systemd user manager
and, if needed, operator-configured lingering.

The program checkout, bulk data and private state must be separate. Private
state defaults to ~/.local/state/burgwaldhydro/DATA-PATH-HASH and must enforce
0700 directories and 0600 files. A disk which ignores chmod cannot hold it.
Use --state-home /native/private/state during setup to override the state base;
use the same XDG_STATE_HOME for transfer commands.

The initial administrator password is generated in an owner-only file whose
path is printed during setup. Read it locally and change it on first sign-in.
Passwords and secrets are never printed by installer or transfer commands.

The webserver binds to 127.0.0.1. To use an independently configured HTTPS
tunnel, pass --public-origin https://your-host.example during setup. The
installer does not create tunnels or open firewall ports. SSH port forwarding
also works. Public station selections remain separate from authenticated data.

## Export on the original machine

Finish running jobs and stop this workspace's webserver and worker first. For
older installations use their existing service manager. Transfers also detect
older directly started Python web/worker processes. Do not edit the registry
through another CLI while exporting.

Explicitly register any secret files that need to move; nothing is searched
in other repositories or copied from your shell environment:

~~~bash
chmod 600 /safe/location/collector.env
python3 -B -m install.transfer --data /path/to/data \
  secret-add --file /safe/location/collector.env --name collector.env
python3 -B -m install.transfer --data /path/to/data \
  export /safe/location/burgwald-private.gpg
~~~

This transfers stations/sites/hardware/deployments, source rows, assignments,
public selection settings, accounts/password hashes, sign-in history and all
explicitly registered secret files. Active sessions, CSRF tokens, login
throttles, bootstrap passwords, old backups, generated private projections,
host paths/configuration and the old HTTPS origin are excluded. Existing source
paths inside historical provenance remain unchanged as evidence.

For a complete data move, include scientific input and prepared/model outputs:

~~~bash
python3 -B -m install.transfer --data /path/to/data \
  export /safe/location/burgwald-complete.gpg --include-data
~~~

Bulk export excludes the private data directory and generated public station
catalog; the latter is rebuilt from the authoritative registry. Other prepared
output under published is included. Symlinks and special files are refused;
resolve linked bulk datasets explicitly. External weather archives and other
data outside the selected data root require their own transfer. The code
checkout is transferred separately, without environment files, private databases
or data containers.

A hidden prompt requests a passphrase of at least 16 characters, with repeat
confirmation for export. Use a long, unique passphrase and transfer it separately
from the container. For automation, --passphrase-file /owner-only/file accepts
a single-line 0600/0400 file. No passphrase argument or environment variable is
supported. A lost passphrase cannot be recovered.

The GPG container uses standard GnuPG AES-256 symmetric encryption with
iterated/salted S2K and modification detection. The passphrase goes through an
inherited pipe, never the command line. GnuPG configuration and caches are
isolated; decrypted contents are not consumed before integrity verification.
[GnuPG passphrase and cache options](https://www.gnupg.org/documentation/manuals/gnupg/GPG-Esoteric-Options.html)

## Import on the destination machine

Import **before** setting up the destination workspace, into an empty data
directory with no private registry for that path. Install Python and GnuPG first
(sudo apt-get install python3 gnupg on Debian/Ubuntu).

~~~bash
python3 -B -m install.transfer --data "$HOME/burgwaldhydro-data" \
  import /safe/location/burgwald-complete.gpg
bash install/install.sh setup --data "$HOME/burgwaldhydro-data" \
  --system-packages --prepare-itzi --services prepare
bash install/install.sh check
bash install/install.sh service start
~~~

The importer validates integrity, manifest, file paths, sizes, SHA-256 checksums,
SQLite identity/schema and database consistency before promotion. It refuses
existing private stores or nonempty data directories, including repeat imports.
For a second import, choose a new destination; there is no destructive merge.
Public files are regenerated when the webserver starts. Account passwords and
roles remain valid, but everyone must sign in again.

Imports require temporary native private storage for the decrypted archive and
validated files, plus staging space on the destination data filesystem. Allow
roughly twice the uncompressed payload on private storage and once on the target
filesystem. The plaintext limit defaults to 100 GiB; increase it explicitly with
the import option --max-bytes NUMBER when needed. Temporary files are cleaned on
normal completion and errors. A forced kill/power loss can leave owner-only
.transfer-* staging directories; remove them after confirming no transfer is
running. Local file permissions do not replace full-disk encryption.

## Optional runtime environment

Registering a secret as runtime.env installs an optional literal NAME=value
file read by the new service runner. Supported names are TTN_APP_ID,
TTN_REGION, TTN_API_KEY, METEODOCK_ARCHIVE, METEODOCK_CLI,
BURGWALDHYDRO_METEO_ARCHIVE,
BURGWALDHYDRO_METEO_CLI, BURGWALDHYDRO_ICON_ARCHIVE,
BURGWALDHYDRO_COURSE and BURGWALDHYDRO_NETWORK. Comment lines beginning with #
and matching outer quotes are accepted; no shell expressions are evaluated.
Other secret filenames are portable opaque files, not automatically consumed.
External collector installation remains independent. Review machine-specific
paths in runtime.env after import before starting services.

## Shared weather and operational forecasts

Set `METEODOCK_ARCHIVE` and `METEODOCK_CLI` for
the destination web process and worker when configuring MeteoDock. The former
`BURGWALDHYDRO_METEO_*` names remain fallback settings. Canonical settings take
precedence. Public-weather acquisition remains external to HyMoSim. Obtain the archive through its own installation and migration
process. Record the archive root and check the adapter catalogue and
latest forecast before enabling the Burgwald operational schedule.
Keep `derived/forecast-inputs/` with the model data when migrating
outputs that must remain reproducible.

After deployment, check the status and charts on `/weather` when
weather publication is enabled. Verify the experimental model status
separately in `/models?view=forecast`. The public release controls and
language selector are documented in the [web guide](../webserver/README.md#public-weather-and-model-results).

## Verification

~~~bash
python3 -B -m unittest install.test_installation -v
~~~

Tests use synthetic records and temporary paths. They cover encrypted round trips,
accounts/history/secret preservation, session revocation, corruption/wrong
passphrases, size limits, traversal/symlink rejection, overwrite/active-workspace
guards, read-only plans, fresh and imported setup, isolated user units and an
actual loopback HTTP startup. No real credentials or station records are exported.
