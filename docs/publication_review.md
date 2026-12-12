# Component validation and publication boundary

The earlier 11 December review covered the regional context. On 12 December the
unconfigured generic core exposed eight test failures/errors among 169 tests.
Those tests assumed regional case names, recipes and real manuals. They now use
explicit synthetic fixtures, including absence-of-regional-context cases. New
contract regressions exercise application events/resources and weather handoffs.

The current anchor evidence and reproduction instructions are maintained in
[anchor_0.1.0.md](anchor_0.1.0.md). Installation testing covers core alone,
application with core, and explicit combined packages, with fresh environments
and no editable/source import dependency. MeteoDock 0.1.0 has its own independent
release tests. Regional installed help/PDF validation is separate from generic
manual transport/authentication tests.

Passing checks establish software and installation behavior on the tested host,
not field calibration, scientific portability, complete provider coverage or
readiness to publish private data. Native solver preflight is distinct from
running a new hydraulic simulation.

Only a curated source snapshot may be considered for transfer. Private development
history, sessions, provider archives, account/registry state, measurements, local
configuration and pending regional team metadata are excluded. Core credit is
Chris Reudenbach alone. Each push, upload, release and manual Zenodo deposit
requires a concrete operator approval; no GitHub-Zenodo integration is authorized.
