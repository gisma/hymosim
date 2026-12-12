# HyMoSim

**Hydrological Monitoring and Simulation**

HyMoSim connects environmental data, monitoring networks and hydrological models
through modular workflows. It is **designed for reuse in different catchments**,
with BurgwaldHydro (private regional application) as its first reference application.

| Responsibility | Implemented scope |
|---|---|
| Data integration | Public weather forecasts, weather-station observations and radar through the independent weather adapter; geodata preparation and provenance |
| Monitoring | Station/site/device/deployment registry, reviewed source assignments, available CSV ingest, status and stage derivation |
| Simulation | Prepared cases and forcing, Itzi event/experimental forecast execution, queues, numerical checks and prepared-result presentation |

Recurring scheduled 48-hour experimental forecasts are implemented. Long-term
stateful GR5H, CMF and HBV-light execution, calibrated observed-discharge
validation and additional instrument readers remain planned. Reuse does not
establish parameter validity or validation in another catchment.

## Develop the core here

This repository is the authoritative source for reusable implementation.
BurgwaldHydro (private regional application) depends on it and owns regional
configuration, reference recipes, scientific extensions, interpretation and its
methods/operator manual. The core does not import the regional package. The
existing weather adapter retains its separate code, version and collection duties.

```sh
.venv/bin/python -m hymosim info
.venv/bin/python -B -m unittest hymosim.test_application
```

For a fresh installation use `bash scripts/install.sh --venv /path/to/environment`;
then `hymosim install ...` provisions an explicitly chosen instance. Optional
`--with-application` and `--with-meteodock` select a combined setup.

The local core environment contains no BurgwaldHydro package. For application
operation use the application's launcher (private regional application).
Independent/combined source setup and installed-wheel workspace operation are
covered by the [installation contract](docs/installation.md). A second real-catchment
transfer and field validation remain separate scientific work. Existing internal module
names and some legacy storage/configuration keys remain for compatibility.

## Documentation

- [Architecture and application interface](ARCHITECTURE.md)
- [Scientific scope and assumptions](SCIENCE.md)
- [Current implementation status](STATE.md) and [active decisions](DECISIONS.md)
- [Documentation index](docs/README.md), instance migration (private operational guide) and [public-release assessment](docs/public_release_0.1_assessment.md)
- Regional manual and EN/DE PDFs (private regional application)

## Licences and citation

Original software: **AGPL-3.0-or-later**. Original standalone documentation and
figures: **CC-BY-SA-4.0**. Citation metadata: **CC0-1.0**. Provider data, dependencies
and project station records retain separate rights; no station-data grant is made.

[Licence scope](LICENSING.md) · [Data rights register](DATA_LICENSES.md) ·
[Third-party notices](THIRD_PARTY_NOTICES.md) · [Software credit](CREDITS.md) ·
[Citation](CITATION.cff). The local anchor candidate is `0.1.0`; its checks and limitations are recorded in
[the anchor report](docs/anchor_0.1.0.md). The source repository is
[github.com/gisma/hymosim](https://github.com/gisma/hymosim). This candidate has not
been pushed or published as a tagged release and has no DOI.
