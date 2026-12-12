# Independent and combined component installation

HyMoSim and MeteoDock are independently installable programs. BurgwaldHydro is a
regional application with an explicit, versioned HyMoSim dependency. Installing
BurgwaldHydro alone therefore installs its required core, not a copied engine.
It does not require MeteoDock or a neighboring core source checkout.

| Selection | Required Python components | Starts automatically |
|---|---|---|
| HyMoSim alone | HyMoSim | Nothing; choose a workspace/full instance explicitly |
| MeteoDock alone | MeteoDock and its declared weather-decoding libraries | Nothing; configure providers and collection explicitly |
| BurgwaldHydro alone | BurgwaldHydro and the declared HyMoSim dependency | Nothing; the application supplies context to the core installer |
| Combined | Explicitly selected core, regional application and MeteoDock | Nothing; model and collection schedules remain separate |

## Shared rules

Linux and Python >= 3.10 are required; verification currently uses Python 3.12.
Install Python's venv support first (Debian/Ubuntu: `python3-venv`). Each repository
has `scripts/install.sh`. The wrappers use the same pip dependency resolution and
option contract: `--venv`, `--editable`, `--plan`, `--wheelhouse`, `--offline`,
`--system-site-packages` and `--no-build-isolation`. An offline wheelhouse must
include build backends and every required dependency; `--no-build-isolation`
requires a backend already available in the selected environment.

The default is a regular package installation. `--editable` explicitly selects
source development. Paths below are supplied examples, not required sibling
names. Setup neither starts services nor acquires weather or model data.
Do not reinstall an environment currently executing a model.

## HyMoSim without either other component

```sh
bash /path/to/core/scripts/install.sh --venv /path/to/core-env
/path/to/core-env/bin/hymosim info
/path/to/core-env/bin/hymosim install --config /path/to/config/core.json setup \
  --profile workspace --data /path/to/core-data --state-home /path/to/private-state \
  --services none
```

This creates an independent generic workspace with station/account administration
and prepared-output readers. It selects no Burgwald recipe, provider archive or
collection job. Use `hymosim web --help` and `hymosim worker --help` for actual
component options. Root options such as `--application` precede the component.

A **full scientific** installation additionally needs `--science` at bootstrap,
R/GDAL dependencies and the separately pinned GRASS/Itzi runtime. A system GIS
installation can be exposed with bootstrap `--system-site-packages --science`;
otherwise install matching GDAL bindings into the selected worker environment. The scientific
Python extra includes NumPy, SciPy, NetCDF4 and PyProj; ODIM radar-grid projection
requires PyProj in both worker and GIS Python. The instance
installer's `plan`, `--system-packages`, `--prepare-itzi` and `check` expose those
requirements. Full checks verify an actual GDAL/NumPy raster write/read in both worker and GIS
Python, so missing bindings or incompatible array binaries fail preflight; a working
web workspace does not prove a numerical model environment is ready. Scientific
input data and an appropriate prepared case remain necessary.

## MeteoDock without HyMoSim or BurgwaldHydro

```sh
bash /path/to/weather-adapter/scripts/install.sh --venv /path/to/weather-env
/path/to/weather-env/bin/meteodock doctor
/path/to/weather-env/bin/meteodock doctor --stations
/path/to/weather-env/bin/meteodock init-config /path/to/new-weather.toml
```

`doctor` is offline and checks installed native/Python libraries and packaged
resources. Station acquisition additionally requires Rscript with `sf`,
`data.table` and `curl`; `doctor --stations` checks these explicitly. `init-config`
never overwrites an existing file or collects data. Review the template's area,
archive root and contact before using `meteodock -c /path/to/new-weather.toml ...`.
Provider `check`, grid preparation, initial collection and optional timer setup
are explicit MeteoDock operator actions, described in its installation guide.

## BurgwaldHydro without a neighboring core checkout

```sh
bash /path/to/regional-application/scripts/install.sh --venv /path/to/regional-env \
  --core-source /path/to/artifacts/hymosim-0.1.0-py3-none-any.whl
/path/to/regional-env/bin/burgwaldhydro info
/path/to/regional-env/bin/burgwaldhydro install --config /path/to/config/region.json setup \
  --profile workspace --data /path/to/regional-data --state-home /path/to/private-state \
  --services none
```

`--core-source` accepts an explicit source directory or wheel. Without it pip must
resolve the declared dependency from an installed package, supplied wheelhouse or
package index. The project is not published to a Python package index; use an explicit
reviewed release wheel or source artifact. `requirements-dev.txt` remains a
convenience for the documented sibling development layout, not the deployment
contract. Prepared EN/DE help/PDFs are package resources. Their authoring sources
and HyMoSim's Pandoc/Node/Chrome renderer remain a source-development workflow.

## Combined setup, explicit connections

```sh
bash /path/to/core/scripts/install.sh --venv /path/to/shared-env \
  --with-application /path/to/regional-application \
  --with-meteodock /path/to/weather-adapter
/path/to/shared-env/bin/burgwaldhydro install --config /path/to/config/region.json setup \
  --profile workspace --data /path/to/regional-data --services none
```

Source directories and wheels can be mixed; no sibling path is inferred. A shared
Python environment is optional. Separate environments connect through the same
CLI/catalog/bundle contract with `METEODOCK_CLI` and `METEODOCK_ARCHIVE`. Put these
settings into the instance's protected `runtime.env` for managed services using
the existing secret-registration/transfer interface. Model queues and the weather
collector retain their own schedules and storage responsibilities.

## Persisted identity and compatibility

Version-2 installation files store the selected installed application definition,
service identity, Python, data and private-state paths. Services restore that
context without relying on the shell that ran setup. Generic instances discard
an unrelated inherited application context. Old version-1 instance files and
unit names remain supported when explicitly selected; do not overwrite a live
migrated instance. Legacy private storage names remain for database/lock identity.

Use [the instance installer](../install/README.md) for dependency provisioning,
service management and encrypted transfer. Current audit evidence and tested
limits are recorded in [publication review](publication_review.md).
