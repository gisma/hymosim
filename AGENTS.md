# Working rules for HyMoSim

- Use English throughout the repository. This includes documentation, directory and file names, code and identifiers, comments, docstrings, user interface text, and commit messages.
- Discuss the scientific scope and data interfaces with the project lead before writing or reusing application code.
- Keep the analysis independently usable. The webserver manages jobs and displays status and prepared outputs. Scientific processing and model execution belong in `analysis/`.
- Give the static model core, statistical modelling, dynamic modelling, and evaluation their own areas. Integrate existing model software through small adapters once its purpose and runtime requirements are clear.
- Review existing data workflows first. Reuse suitable steps from the course project and available sources with documented provenance. Use KlimaCheck 1.1 as the reference for the user workflow and operational responsibilities.
- Obtain every ICON input exclusively through the existing weather adapter. Consume its forecast status and validated forecast bundle. Do not manage a collector, create provider profiles or archives, read provider archive files, repair grids, or implement acquisition fallbacks in HyMoSim or its applications.
- Keep data interfaces small. Check time reference, units, spatial reference, and coverage where they affect the analysis. Use dataset identifiers and provenance in routine operation. Add checksums when they serve a specific purpose.
- Label observations, derived quantities, simulations, and forecasts. Document model assumptions.
- Store large datasets and model outputs outside the code repository. Keep historical material and its provenance in `legacy/` once the material has been located.
- Maintain [ARCHITECTURE.md](ARCHITECTURE.md) for responsibilities, [SCIENCE.md](SCIENCE.md) for scientific assumptions, [STATE.md](STATE.md) for project status, and [DECISIONS.md](DECISIONS.md) for decisions.

- The core must remain usable without importing the Burgwald application. Read regional choices through the small application definition; public-weather acquisition stays in the existing adapter.

- Maintain generic methods/interfaces in the core and regional methods, source use and team credit in the application. Keep package, CFF and inactive Zenodo-draft versions consistent; data rights stay separate from original-code/document licences. Preserve dated combined-project notes as historical material rather than current status.

- Keep installation-specific source, data and protected-state paths in operator configuration outside the repository.
- Repository visibility, release tags and external integrations are operator decisions; do not change them as incidental code edits.

- Before each upload, push, release or deposit, obtain explicit operator approval
  for the concrete content, destination and visibility. Do not connect GitHub to
  Zenodo, send emails or invite contributors automatically.
