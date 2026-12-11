# Validation scope

The reviewed development implementation passed 169 core Python tests and 37
adapter tests, plus synthetic R acquisition and delineation checks on Linux with
Python 3.12.3. Separate fresh environments exercised HyMoSim alone, MeteoDock
alone, the regional application with its declared core dependency, and all three
together. Runtime checks were repeated while source copies were unavailable.

Checks covered generic/regional instance setup, persisted application context,
authentication, protected configuration, packaged EN/DE help/PDFs, native weather
libraries and installed-path user units. The optional scientific profile checked
worker/GIS Python, R, GRASS and the separately pinned Itzi 26.6 runtime. These are
installation and software-contract checks, not field validation or a second
real-catchment transfer. No real input/measurement dataset is bundled.

This candidate changes publication documentation and excludes private development
material. Its software payload is compared with the secured development commit;
additional candidate checks and archive hashes are retained in the export record.
Version/citation finalization and public release remain separate steps.
