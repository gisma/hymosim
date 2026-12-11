# HyMoSim source status

This source repository is publicly available. Current development package version:
**0.1.0.dev0**. Release metadata/version finalization remains a separate step.
This repository has a publication history starting from a curated source export and contains no imported
private development history, datasets, accounts, credentials or operating logs.

Implemented: independent core installation and explicit combined setup; monitoring
registry and available ingest; prepared cases, rainfall/forcing and Itzi execution;
job control, result readers and persisted application context. The core does not
require the regional package or an installed weather adapter to manage a workspace.

Regional recipes and numerical presets retain their documented provisional scope.
A second real-catchment validation, additional instrument readers and continuous
model adapters remain open. See [architecture](ARCHITECTURE.md),
[scientific scope](SCIENCE.md), [installation](docs/installation.md) and
[validation evidence](docs/validation.md).
