# Application manual renderer

The reusable renderer is maintained in HyMoSim. Regional source text, structure,
source catalog, diagrams and generated manuals belong to the application.

```sh
python3 ~/dev/hymosim/docs/manual/build.py --source-dir ~/dev/burgwaldhydro/docs/manual --pdf
```

The server reads only the manual directory explicitly selected by the application.
No regional Python package is imported to locate documentation. Builds preserve
matching EN/DE chapter and source IDs and reject missing core evidence paths.
Externally held historical evidence is labelled, not copied into the framework.

The application structure supplies the localized cover/footnote brand and review
date. Current PDF filenames retain the Burgwald application's existing route
compatibility; the prepared web routes are unchanged. The renderer does not supply
a hardcoded publication date or claim that a generated manual is a software release.
