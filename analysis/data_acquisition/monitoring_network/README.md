# Monitoring network

The independent [station registry](../../../station_management/README.md) owns station, site, hardware and assignment metadata. The former workbook/map-derived `planned_stations.gpkg` and `sensor_assignment.csv` are import evidence. Normal acquisition and model delineation read a registry-generated interface through [registry.R](registry.R); they never refresh a parallel planning inventory. The initial transfer preserves original rows and leaves all unverified identities/assignments explicit.

## File-based ingest and stage

`mikrotik.py` reads `data/<device>.csv` from the default raw GitHub URL or a supplied local folder. It discovers devices from available filenames and the optional device list. The code captures a raw byte copy and source, retrieval time and SHA-256. A local Git source can supply a revision. It writes normalised per-device observations with reception time and QC flags. A fetch can succeed for some devices and report others unavailable while retaining earlier device files. [Device ingest](mikrotik.py)

~~~sh
python3 analysis/data_acquisition/monitoring_network/mikrotik.py ingest
python3 analysis/data_acquisition/monitoring_network/mikrotik.py ingest --source /path/to/source
python3 analysis/data_acquisition/monitoring_network/derive_stage.py init
python3 analysis/data_acquisition/monitoring_network/derive_stage.py derive
~~~

These commands use the Python standard library. The workspace queues ingest, registry assignment export and stage derivation separately. This repository does not connect to TTN Storage or schedule the sensor import and stage tasks. [Task definitions](../../../spec/task_protocol.py)

`init` generates a read-only assignment projection beside the private registry. Complete assignments through Station management or its independent CLI. `derive` reads the registry directly and accepts only reviewed assignments with verified hardware/site identity, matching exact deployments and method geometry. It selects `ok` metre-valued readings inside the assignment's half-open UTC validity window. DDS75-LB stage is reference height minus distance; PS-LB stage is probe offset plus reported water depth. Its barometric flag describes the supplied correction status; no pressure compensation is calculated.

Outputs carry an input revision. The workspace withholds stage after registry/observation changes until derivation is repeated; reruns remove obsolete site outputs. This does not make an older retained source archive live telemetry. HOBO stage, SenseCAP rain intervals, rating application and observed discharge remain open. [Stage writer](derive_stage.py) · [File formats](../../../spec/interfaces.md)
