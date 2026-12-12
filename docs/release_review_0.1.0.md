# HyMoSim 0.1.0 release review

This review covers the selected curated source, not private development history or
an unverified collection of local data. Every selected text file is inventoried
with its line count, size and digest. Automated checks parse all Python, JSON, R,
JavaScript/MJS and shell sources; validate local documentation links, metadata and
licence annotations; and inspect archives. Manual review traces authentication,
request/queue validation, adapter ownership, time/unit/grid semantics, rainfall
partitioning, output projection, retention, private transfer and installation.
Automated per-line checks and manual flow review are distinct evidence; neither
is a formal proof that every possible bug is absent.

## Confirmed defects corrected

| Finding | Resolution | Regression/evidence |
|---|---|---|
| ODIM projection runtime omitted from science dependencies | Declare PyProj; check actual GDAL/NumPy raster write/read in worker and GIS Python | Missing-projection and worker-array preflight regressions; fresh scientific profile |
| Unconfigured consumer could invoke old weather collection/mirror paths | Retire station/radar/ICON/Open-Meteo acquisition entry points; require MeteoDock bundles for ICON; retain cached historical Open-Meteo replay | No-queue/no-direct-archive regressions and synthetic R checks |
| Missing event fields could escape as an internal request error | Validate object shape and required fields before queue creation | Invalid request regression |
| Adapter stdout could fill while progress stderr was drained first | Drain progress concurrently with the manifest JSON | 200 kB manifest/progress subprocess regression with timeout |
| Invalid duration/sealing fractions or negative historical rain could produce invalid quantities | Explicit finite/range checks before calculation | Scientific-input regressions; valid-case mass conservation unchanged |
| SPDX inventory JSON was misidentified as a licence; unused reference texts mixed with applicable grants | Move provenance inventory to licensing; retain only applicable original-work texts in LICENSES; retain external rights register | REUSE lint, original text hashes and scope checks |
| Release prose still said development version or not pushed | Align README, licence/citation, status and package metadata | CFF schema, version parity, package rendering and local-link checks |

Non-security SHA-1 product suffixes keep their existing spelling and are marked
`usedforsecurity=False`; they are not integrity/authentication checks. Payload and
artifact integrity remain SHA-256. Unused Python imports/variables were removed.

## Security scanner triage

The security scan is advisory, not a vulnerability verdict. Dynamic SQL identifiers
come from fixed schemas/allowlists while values use parameters. Reported loopback
HTTP/test-path/password patterns belong to synthetic fixtures. Provider URL/XML
readers and the owner-invoked workbook importer are reviewed in their actual trust
contexts; no anonymous upload/import or external-entity feature is added. Low-level
subprocess calls use argument arrays and fixed adapters rather than untrusted shell
strings. Detailed findings and line locations remain in the protected review log.

## Deliberate limits

The scientific parameter presets remain provisional. No second-region transfer,
field calibration or observed-discharge validation is established. Static multi-run
maps are not a synchronized time animation or a whole-region hydraulic calculation.
Retired acquisition is a compatibility change for unconfigured legacy callers;
configure MeteoDock or explicitly replay already retained observations. The live
operational checkout is not modified by preparing this release.

The declared minimum Python remains 3.10; this review exercises Python 3.12 on
Linux. Native GDAL/GRASS/Itzi and R requirements remain explicit. Source/wheel/sdist
must be generated from one reviewed commit and rechecked after any source change.
Publication, DOI assignment and Zenodo integration are separate from these checks.
