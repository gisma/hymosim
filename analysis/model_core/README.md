# Static model core

Regional examples require an explicit application definition, such as
`HYMOSIM_APPLICATION=/path/to/burgwaldhydro/application.json`, and an external
`BURGWALDHYDRO_DATA=/path/to/data`. The latter environment key is retained for
compatibility. Choose authorized input paths; do not infer a local dataset from
the core checkout location. Public weather acquisition remains in the existing
adapter. These examples do not enable a collector or release project data.

Station identity, WGS84 position and site context come from the authoritative station registry through [the generated model-site interface](../data_acquisition/monitoring_network/registry.R). Delineation produces separate snapped calculation cells and catchments. Changing a selected registry reference position makes the former regional geometry outdated; rebuild delineation before preparing or running those cases. The former planning GeoPackage is migration evidence, not the current station inventory.


The static core prepares terrain-based candidate catchments, measurement and calculation points, and spatial inputs. Candidate status describes the computed delineation and terrain coverage. The code does not establish a final domain for the entire Burgwald. The separate active Itzi case preparation also requires fixed weather inputs. [Station case preparation](../run_control/prepare_case.py)

## Outlet and terrain coverage check

Run the commands from the repository root.

```sh
Rscript analysis/model_core/delineate.R
Rscript analysis/model_core/delineate.R --extend
Rscript analysis/model_core/test_delineation.R ../burgwaldhydro-data
```

The default input is the 10 m terrain raster in the Burgwald course project. An explicit raster path can be passed in EPSG:25832. The command uses R, `sf`, `terra`, and a local GRASS GIS installation. The `--extend` mode also uses `curl`. If there is an upstream coverage flag, it adds 5 km to the terrain search extent, aligns it to the source tile grid, and reruns the computation on a uniform 10 m WCS mosaic. It attempts up to two extensions. Raw tiles and their request manifest are cached under `raw/hvbg/dgm1_wcs_10m`. [HVBG WCS guide](https://hvbg.hessen.de/sites/hvbg.hessen.de/files/2025-04/anleitung_wcs2.0_qgis_v1-bf.pdf)

The original Mikrotik survey coordinates are preserved in `measurement_sites`. The computed `calculation_cells` record the grid position, shift in metres, evidence used, and any review flags. The method searches within 100 m and prioritises drainage cells along the corresponding mapped watercourse. Nearby mapped or terrain-only matches, competing flow paths, junction notes, and shifts exceeding three raster cells require review. The result also flags a nearby flow with over ten times the contributing cell count of the chosen cell. These search and review thresholds are working assumptions for the initial grid.

GRASS `r.watershed -s` calculates single-direction flow. A measurement site is a downstream-most candidate if its calculation cell does not drain to another instrumented cell. GRASS `r.water.outlet` calculates the corresponding upstream area. This produces a provisional outlet set and allows a receiving stream to occur more than once in the set. Catchments can include inflows from outside the Burgwald. Negative accumulation and contact with the terrain or NoData boundary are reported as open terrain coverage. The candidate envelope retains the initial acquisition extent and adds any area required by the computed catchments. It carries coverage and review flags. [GRASS r.watershed](https://grass.osgeo.org/grass-stable/manuals/r.watershed.html) · [GRASS r.water.outlet](https://grass.osgeo.org/grass-stable/manuals/r.water.outlet.html)

The results are written to `derived/catchments/delineation.gpkg` in the data directory. The four base layers include `candidate_catchments` and `candidate_acquisition_extent`. A successful tributary calculation can add `tributary_catchments`. The acquisition commands continue to read `static/acquisition_extent.gpkg` until a domain is confirmed.

## Tributary domains with internal gauges

The same run attempts to delineate a candidate domain per Burgwald tributary down to its mouth into a larger receiving stream. The mouth is
found on the terrain: following the D8 flow path downstream from the downstream-most site, it is
the last cell before the first junction where a larger branch joins and that lies within 50 m of
the mapped receiving river of the group. With no mapped match, the first junction with a branch larger than twice the upstream tributary is used and flagged if available. The nearest mapped watercourse at the mouth (within 50 m) is reported as a
check only. Sites upstream on the tributary become internal gauges; sites on the receiving river
of their group keep their candidate catchment. `tributary_catchments` in `delineation.gpkg`
records area, mouth, distance from the lowest site, the sites inside, and flags for contact with
the terrain edge and for parts beyond the 1 m hydraulic terrain; `derived/catchments/tributary_mouths.csv`
lists every downstream-most site with tributary and joining areas (cells) and the mapped name.

The separate resolution-specific builder consumes the regional delineation and rebuilds the terrain and catchments at 10, 5, 2 or 1 m (default 5 m). The optional station filter keeps domains containing the given station ID.

~~~sh
Rscript analysis/model_core/domains.R 10 108
~~~

It publishes terrain under `derived/r<resolution>m/terrain/` and domain polygons, gauge catchments and gauge points under `derived/r<resolution>m/catchments/`. The current station case path still uses `build_domain.py` and its fixed 10 m grid from `candidate_catchments`. The web and worker do not use the resolution-specific domain products. [Resolution builder](domains.R) · [Station domain builder](build_domain.py) · [Active layout](../../spec/cases.py)

## Compare stream sources

After direct elevation and watercourse retrieval, run the two source assignments
on the same grid and the same GRASS terrain flow directions.

~~~sh
BURGWALDHYDRO_DATA=/path/to/data Rscript analysis/model_core/delineate.R --compare-networks
~~~

The screening grid is a 10 m block average of the directly retrieved 1 m DGM.
Both passes apply the existing outlet assignment with the same 100 m search
radius. The measurement point and the chosen terrain cell remain separate.
The comparison records the nearest mapped feature and its distance for each
source, the chosen cells and their separation, and their provisional
downstream-most status. Edge-related flow accumulation remains flagged.
This mode compares point assignments on the starting extent; it does not
finalise basin boundaries or infer the real channel from proximity.

The CSV and GeoPackage under derived/catchments contain the original sites
and the two sets of calculation points. The separate source layers are under
static/watercourses.
