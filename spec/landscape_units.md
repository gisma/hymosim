# Landscape units: integrating the course S1–S4 chain (proposal, 1 Dec 2026)

Proposal for discussion. The stage-2 storage model would use course-derived landscape segments cut at catchment boundaries. The current checkout has no command to generate, copy or connect these segments to a runnable model. The inherited static staging covers terrain, OSM layers, CORINE and vegetation rasters. The following notes describe earlier investigations of external code and a proposed integration. [Static staging](../analysis/data_acquisition/geodata/seed.R) · [Model decisions](../DECISIONS.md) · Source code audit (private historical evidence; see the documentation archive)

## 1. Findings in the course repository (read in code on 1 Dec 2026)

Course repository `~/edu/R-courses/LV-19-d19-006-25-R`, licence file CC0 1.0. Its `AGENTS.md` forbids code changes there, so the logic is taken over here with attribution (source file path and commit in each header), not changed there. All productive paths are resolved through `src/_core/outputs.tsv`.

| Stage | Script | Inputs | Outputs | External source and tools | Needed here |
| --- | --- | --- | --- | --- | --- |
| S1-1 | `01-1_get_base-geodata.R` | – | `aoi_dgm`, `aoi_dom`, `aoi_clc`, `osm_by_key` | HVBG download centre, DGM1/DOM1 for 13 municipalities (URL carries the download date); CORINE; OSM | Terrain: no, this repository already retrieves HVBG DGM1/DOM1 (`analysis/data_acquisition/geodata/elevation.R`). CORINE only if RF labels stay CLC-based |
| S1-2 | `01-2_get_cdse-sentinel-data.R` | AOI | `s2_pred_stack_<year>` | Copernicus Data Space (STAC + `CDSE::GetImage`, credentials `CDSE_ID`, `CDSE_SECRET`); per year the summer day with the lowest mean cloud cover; 12 bands + EVI, kNDVI, SAVI at 10 m (evalscripts `src/tools/*.js`) | Yes: only input of the segmentation |
| S1-3 | `01-3_get_gdalcubes-sentinel-data.R` | AOI | 2018–2022 cube, mean kNDVI | Element 84 earth-search v0 | No (only for bfast) |
| S1-4 | `01-4_get_dwd-data.R` | – | DWD stations | DWD CDC | No, this repository has its own |
| S2-1 | `02-1_processing_dem-derivates-saga.R` | `aoi_dgm` | `relief_stack_10m` (DEM, slope, aspect, 10 curvatures, TPI 30/50/100 m), `hydro_stack_10m` (flow accumulation, Strahler order, watershed id, distance to channel) | SAGA via Rsagacmd | Relief: yes. Hydrology: see decision 1 |
| S2-2 | `02-2_processing_dom-biostructure-derivates.R` | `aoi_dgm`, `aoi_dom` | `chm_mean_10m`, `chm_p95_10m`, `chm_sd_10m`, `canopy_fraction_10m` | terra | Yes |
| S2-3 | `02-3_processing_burgwald-dwd-windfield.R` | DWD wind | wind tables, wind roses | – | No |
| S2-4 | `02-4_processing_bfast-classification.R` | kNDVI cube | bfast results | bfast | No |
| S2-5 | `02-5_processing_seg_clc_trainDF.R` | segments, CORINE, predictor stack | training table | – | With S4-3 |
| S2-6 | `02-6_clim_main_RSK_Hessen.R` | DWD KL | climate grids | meteoGermany variant | No (forcing has its own module) |
| S3 | `03-1_analysis_base-segmentation.R` | `s2_pred_stack_2021`; `chm_p95_10m`, `canopy_fraction_10m` only for the candidate scales | `layer0_segments` | OTB 9.1.1 via link2GI at a fixed path `~/apps/otb911`: z-score (BandMathX), PCA with 6 components, LargeScaleMeanShift; parameter choice by stability (adjusted Rand index under local perturbation, score = ARI − 0.5·SD); size cutoff at the knee of the label-size distribution; polygonised and clipped to the course box 8.70–9.00° E, 50.85–51.05° N | Yes |
| S4-2 | `04-2_signatures_physio_metrics.R` | segments, relief and hydro stacks, wind summary | physio and hydro attributes | terra/exactextractr | Yes, without wind |
| S4-3 | `04-3_signatures_RF-segs_classification.R` | segments, predictor stack, training table | class probabilities per segment, class, AOA, DI | randomForest, caret, CAST (spatial folds, forward feature selection), sperrorest | Yes (see decision 4) |
| S4-4 | `04-4_signatures_biostructure_metrics.R` | segments, canopy rasters | biostructure attributes | – | Yes |
| S4-1 | `04-1_signatures_landscape-metrics.R` | segments, CORINE, classification | landscape metrics | – | No |
| S4-9 | `04-9_signatures_attrstack_join_metrics.R` | all S4 layers | `layer0_segments_attrstack_metrics` | – | Replaced by the unit table below |
| S5 | `05-*` | attribute stack | site selection | – | No |

Observed results:

- The saved segmentation chose scale `s60m` (spatial radius 6 px, range 0.12, minimum size 80; ARI 0.846, SD 0.063). It has 29,828 segments covering 469.1 km², which matches the course box (about 467.9 km²); no gaps are visible in the area sum.
- Watersheds do not enter the segmentation (by design: inputs are the Sentinel predictors only).
- Catchment 114 (2.1391 km², `derived/r10m/catchments/domains_108.gpkg`): 169 segments touch it; 101 lie at least 95 % inside (1.629 km²), the rest cross the boundary. The class probabilities `p_*` sum to 1 per segment and are not cover fractions.
- The course box ends at 8.70° E; the Senkelbach catchment (site 139) reaches 8.69457° E (STATE.md). Units must cover the domain envelope of this repository, not the course box.

Toolchain observed in the course code: R (terra, sf, link2GI, Rsagacmd, exactextractr, rstac, CDSE, randomForest, caret, CAST, sperrorest), OTB 9.1.1 at a fixed local path, SAGA. Whether these are installed on the processing machine is not checked here.

## 1b. Data acquisition in the course chain (inventory, 1 Dec 2026)

The course chain retrieves far more than the segmentation needs. Inventory from all URLs and retrieval functions in `src/` and from `data/raw` (about 45 GB, of which 32 GB DWD station files and 10 GB DWD KL daily files).

| Provider and product | Course entry point | Course use | In this repository |
| --- | --- | --- | --- |
| HVBG DGM1 and DOM1, 13 municipalities | `01-1_get_base-geodata.R` (download-centre URL with the download date) | terrain, canopy height | own primary-source retrieval (`geodata/elevation.R`, `extend_terrain.R`); the course copy is still staged by `seed.R` |
| CORINE Land Cover 2018, 100 m raster (EEA, `31916.zip`; the course names it "clc5") | `01-1_get_base-geodata.R` | RF training labels, landscape metrics | copied 100 m raster only; ALKIS is the land-use source here (29 Nov 2026) |
| OpenStreetMap, keys highway, landuse, natural, waterway, building, railway | `get_osm_burgwald_by_key()` (osmdata, Overpass) | context layers | own OSM retrieval for structures; watercourses and land use copied |
| Sentinel-2 L2A, yearly summer scene, 12 bands + EVI, kNDVI, SAVI | `01-2_get_cdse-sentinel-data.R` (CDSE STAC and Process API, credentials) | segmentation and RF predictors | missing |
| Sentinel-2 cube 2018–2022, monthly, kNDVI mean | `01-3_get_gdalcubes-sentinel-data.R` (Element 84 earth-search v0) | bfast disturbance signals | missing |
| DWD hourly precipitation R1 and hourly wind FF/DD, historical + recent | `burgwald_get_hourly_dwd()` via `01-4_get_dwd-data.R` | forcing, wind field | 5-minute precipitation only; no hourly wind |
| DWD 10- and 5-minute precipitation, historical + recent | `burgwald_get_subhourly_precip()` | forcing | 5-minute precipitation retrieved here |
| DWD RADOLAN RW recent (binary) | `burgwald_get_radolan_rw_recent()` (rdwd) | radar precipitation | RW (ASCII) and YW retrieved here |
| DWD KL daily, Germany (precipitation RSK, sunshine SDK, cloud NM, humidity UPM, vapour pressure VPM, pressure PM, temperatures TMK/TXK/TNK/TGK) | `kl_daily_core_prepare()` via `02-6_clim_main_RSK_Hessen.R` | kriging with external drift to a 500 m grid (meteoGermany variant) | missing; daily temperature for evapotranspiration would come from here |
| SRTM Germany DTM (opendem.info) | `prepare_DEM()` | drift variable of the 500 m climate grids | missing |
| GADM 4.1 Germany, level 1 | climate scripts | state outline (Hessen) | missing |
| GHCN daily and monthly | empty provider folders | – | – |

Hourly air temperature is retrieved by neither chain. Temperature is to come from the project's own rain stations; DWD is the fallback (daily KL as above, or hourly air temperature, to be added).

## 2. Proposed module

`analysis/model_core/units/`, part of the static model core. Stages keep the course numbering in their file headers for traceability.

1. **Inputs.** Terrain from this repository's resolution branch (HVBG DGM1/DOM1). Sentinel-2 through a new acquisition job with provenance (scene id, date, cloud cover, retrieval date, licence). Soils (BFD50) and ALKIS from the existing acquisition.
2. **Features.** Relief and hydrology in GRASS, vegetation structure (see section 3) and multi-temporal Sentinel-2 features on the 10 m grid of the domain envelope.
3. **Segmentation.** The S3 logic (standardisation, PCA, mean shift, stability screening by ARI) rebuilt with GRASS `i.pca` and `i.segment`, extent = domain envelope. One segmentation at 10 m, independent of the terrain resolution branch, because its input is 10 m Sentinel data.
4. **Cut.** Intersection with the non-overlapping inter-gauge catchments of a domain (the area between a gauge and the gauges upstream). Each piece gets a new `unit_id` and keeps `parent_segment_id` and `catchment_id`. Only needed when a whole domain is computed; a single gauge catchment is cut at its own boundary.
5. **Signatures.** Recomputed per unit from the rasters (no inheritance from the parent segment): relief, biostructure, soils (BFD50 class, nFK class midpoint labelled as assumption), RF class probabilities (S4-3).

Output: `derived/r<res>m/units/<domain_id>.gpkg`, layer `units` (`unit_id`, `parent_segment_id`, `catchment_id`, `area_m2`, attributes), plus `units_provenance.json` with source datasets, course file and commit, tool versions and parameters.

Verification: the first run on the course box is compared with the course segmentation (ARI between both, segment count and size distribution) before the extent is changed.

## 3. Discussion of 1 Dec 2026

- **Toolchain (superseded for segmentation, see section 4).** GRASS is needed for Itzi anyway. `i.segment` offers `method=mean_shift` with spatial radius, range bandwidth and a minimum size whose final step merges small segments into their best neighbour (no masked gaps, unlike the course chain), and a `bounds` map that keeps segments from crossing given borders ([GRASS 8.5 manual](https://grass.osgeo.org/grass85/manuals/i.segment.html)). PCA, relief (slope, aspect, curvatures, TPI) and hydrology (flow accumulation, basins, stream order) have GRASS equivalents. The stability screening (ARI under perturbation) is our own code around the segmentation. Consequence: the GRASS mean shift is not the OTB LargeScaleMeanShift, so the course segmentation cannot be reproduced exactly; the check becomes a comparison (ARI between both segmentations on the course box), not a reproduction.
- **Extent.** The course box (8.70–9.00° E, 50.85–51.05° N, about 469 km²) is a rectangle around the Burgwald, not the Burgwald. The 16 downstream-most gauge catchments of 28 Nov 2026 cover 208.3 km² (`derived/catchments/delineation.gpkg`); the tributary domains down to the mouths are larger. Units are built on the domain envelope.
- **Sentinel-2 brings the annual dynamics into the attributes.** Instead of one summer scene, a multi-temporal series (seasonal composites or phenology metrics per unit). Which composites, and whether the segmentation itself uses one season or several, is open.
- **Vegetation structure from airborne laser scanning, as in `~/dev/tls-tree-climate`.** That chain (`src/microclimate_ALS_tc_v4.R`, `src/new_utils.R`) normalises the point cloud (lidR, CSF ground filter), voxelises at 2 m, converts pulse counts to leaf area density with Beer–Lambert (k = 0.3), derives profile traits (mean, maximum and height of maximum LAD, skewness, kurtosis, entropy, CV, vertical evenness) and clusters them (PCA, NbClust, k-means) into structure types. For the storage models this gives leaf area per unit, a direct input for interception capacity, instead of canopy height from DOM minus DGM. Open: availability and licence of the HVBG point clouds (statewide ALS campaigns "Laserscan 2", 2015–2021, [HVBG](https://hvbg.hessen.de/sites/hvbg.hessen.de/files/2022-09/landesweites_laserscanning_hessen_2.pdf)), and tile-wise processing, since the chain was built for a small forest site and warns about memory.

## 3b. Reference: `~/dev/metashape-qc-engine` Level-1B (read on 1 Dec 2026)

Read: `WORKFLOW_CHAIN.md`, `docs/LEVEL1B_METHOD_CORE_MAP.md` (current method, run contract v6), `config/level1b_default.yaml`, `docs/LEVEL1AB_SENSITIVITY_METHODS.md`, `docs/paper/methods.qmd`, `metashape_qc_engine/level1b/` (about 15,800 lines of Python, 27 test files).

**Idea.** Segmentation is treated as scene-adaptive support selection with stability evidence, not as a parameter search with a winner. Scales and feature tolerances are derived from the scene; a factorial ensemble of segmentations is run; units are accepted on boundary and centroid persistence; the output is evidence, not a quality class.

**Chain.**

1. Valid analysis mask (the population for all statistics).
2. Feature stack. For UAV RGB a fixed six-band proxy stack (ExGR, ExR, brightness, two directional GLCM inertia bands on RGB-PC1 and their ratio).
3. Robust scaling per band: 2nd–98th percentile midpoint to 0, half-distance to 1, clipped to [−1, 1].
4. Spatial scale ladder from a robust multiband empirical variogram (median half squared feature distance, logarithmic lags, four directions, sill = median of the last 25 % of lags); stable first crossings of the sill fractions 0.25, 0.50, 0.75, 0.95 inside an admissible radius domain.
5. Feature tolerance (`ranger`) from kNN distance distributions summarised by the half-sample mode; the first stable three-k plateau selects k; the mode and the bounds of its shortest half interval give three ranger levels.
6. Ensemble: scale × ranger × four translated hexagonal seed lattices (seeds snap to local multiband-variance minima), capped by a candidate budget (48). Each member is one SAGA Seeded Region Growing run (`imagery_segmentation 3`; ranger as feature variance `SIG_1`, radius as position variance `SIG_2`). Helper calls: `imagery_segmentation 2` (variance surface) and `grid_tools 26` (distance to seeds).
7. Step 9a: per candidate family a support score as the geometric mean of four bounded components: seed-phase, ranger and radius boundary agreement (scale-relative tolerance b = max(0, 1 − d/r)) and an area-weighted scale match of segment and candidate radius; each aggregated across runs with median − 1.4826·MAD.
8. Step 9b: if the two best families are not adjacent on the scale ladder, both are reported and the chain stops for the analyst; if adjacent, one midpoint family is evaluated and handed off only if its gain share exceeds 0.5.
9. Centroid-seed stabilisation: centroid density maxima supported by at least 6 of 12 runs, 3 of 4 seed phases and 2 of 3 ranger levels, linked across adjacent scales as mutual nearest neighbours; one final SAGA run with these seeds at the handed-off radius and ranger. No recursive feedback, no consensus merge.
10. Step 10: labels and polygons, per-segment statistics with exactextractr, quality evidence without a threshold class.

**Observations.**

- Only steps 1–2 and the defaults are sensor-specific (RGB band mapping, black/white border rules, GLCM radii in centimetres, radius domain 0.1–4 m). Steps 3–10 work on any scaled feature stack.
- The runner entry point accepts only an RGB orthomosaic (`--rgb-ortho`); the channel step is hard-wired to the RGB/GLCM recipe. A feature-stack entry (stack + valid mask, starting at scaling) does not exist yet.
- `docs/paper/methods.qmd` still describes the earlier ranking (one-pixel tolerant boundary agreement, fixed plausibility coefficients 0.35/0.35/0.20/0.20/0.50/0.10, and failure when no stable HSM plateau exists). The core map marks these as legacy and states the current four-component support score and the weak-plateau fallback with a warning. The paper text should follow the core map.
- The SAGA version used for the reference results is not recorded in the run provenance.
- Licence: `LICENSE` is BSD 3-Clause (UC Davis, upstream AM2 code); `NOTICE.md` names the project's own scripts as Copyright 2026 Reudenbach, Opgenoorth, Mestre Runge without a separate licence statement.

**Transfer to landscape units.** Use the engine as a pinned dependency rather than copying code, with (a) a feature-stack entry point (multi-temporal Sentinel-2 stack, optionally structure bands, valid mask = domain envelope), (b) a configuration for 10 m pixels with a metric radius domain for landscape units, (c) the SAGA version recorded in provenance. SAGA is installed as in the reference repository (`saga_cmd` on the path).

## 3c. Which Level-1B elements to take over (proposal, 1 Dec 2026)

Runtime of the full Level-1B chain is critical (up to 48 SAGA runs plus a midpoint family and a final run). Unlike centimetre UAV data, the relevant scale for 10 m Sentinel-2 landscape units is largely known, so the scene-adaptive scale search is not needed.

| Element | Take over | Reason |
| --- | --- | --- |
| Robust per-band scaling (2nd–98th percentile to [−1, 1]) | yes | cheap; makes multi-temporal bands comparable |
| Ranger from the half-sample mode of kNN feature distances | yes | cheap (sample-based, no segmentation); replaces the fixed ranger ladder of the course |
| SAGA Seeded Region Growing with a controlled hexagonal seed lattice snapped to local variance minima | yes, one realisation per scale | deterministic, full coverage without masking, no chain growth; one run per scale |
| Fixed scale(s) set for Sentinel-2 | yes, one or two radii | scale is known well enough; no variogram ladder |
| Variogram scale ladder | no (at most as a one-off diagnostic) | scale is not the open question at 10 m |
| Ensemble scale × ranger × seed phase, Step 9a/9b, centroid-seed stabilisation | no | main runtime cost; benefit for storage-model units not shown |
| ARI screening and size-knee masking of the course | no | replaced by the above |

Check on the course box with the 2021 stack: unit sizes, coverage, within-unit variance of the attributes used by the transfer functions, and runtime, against the course segmentation.

## 4. Decisions

Made on 1 Dec 2026:

1. Toolchain: GRASS for terrain, hydrology and the rest of the chain (the version used for Itzi). Segmentation as in `metashape-qc-engine` Level-1B: SAGA Seeded Region Growing (`saga_cmd` installed as in that repository), OTB for its auxiliary steps; `i.segment` is not used.
1a. Scale selection: the ARI screening of the course is dropped. Only selected Level-1B elements are taken over (section 3c).
2. Extent: the domain envelope of this repository, not the course box.
3. Sentinel-2: a multi-temporal series that carries the annual dynamics into the attributes, not a single summer scene.
5. Inputs for the first version: Sentinel-2 time series and terrain morphometry only; leaf area from a multi-temporal Sentinel-2 LAI. ALS structure is not used for now.

Open:

3a. How the selected elements are used: imported from a pinned `metashape-qc-engine` (scaling, HSM ranger, controlled seeds, SAGA call) or reimplemented here in a small module.
3b. Segment radius for landscape units at 10 m (one or two values, metres).
4. Sentinel-2 composites: which periods and indices, and whether the segmentation uses one season or several.
5a. Scale: not set. At 10 m its influence is expected to be small but it must be examined (morphometry); a multi-scale, stabilised derivation is an option.
6. Labels for the land-cover classification: CORINE as in the course, ALKIS, or HessenForst forest-inventory data.
7. Which further course retrievals are taken over now (table 1b): the 500 m daily climate grids from DWD KL (temperature fallback, long-term forcing) and hourly wind are candidates; the gdalcubes cube and bfast are not needed for the storage models.
