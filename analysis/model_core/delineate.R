#!/usr/bin/env Rscript

script <- normalizePath(sub("^--file=", "", grep("^--file=", commandArgs(), value = TRUE)[1]))
source(file.path(dirname(script), "outlets.R"))
source(file.path(dirname(script), "network_comparison.R"))
source(file.path(dirname(script), "systems.R"))
repository <- dirname(dirname(dirname(script)))
source(file.path(repository, "analysis", "data_acquisition", "monitoring_network", "registry.R"))

grass <- function(module, ...) {
  status <- system2(module, shQuote(c(..., "--quiet")))
  if (status != 0L) stop(module, " failed with status ", status)
}

delineate <- function(terrain, data_dir, radius_m = 100, compare = FALSE) {
  scratch <- tempfile("burgwald-hydrology-")
  dir.create(scratch)
  on.exit(unlink(scratch, recursive = TRUE), add = TRUE)
  terra::terraOptions(tempdir = scratch)
  elevation <- terra::rast(terrain)
  if (!terra::same.crs(elevation, "EPSG:25832")) stop("Terrain must be in EPSG:25832")

  grass("r.in.gdal", paste0("input=", terrain), "output=terrain")
  grass("g.region", "raster=terrain")
  grass("r.watershed", "-s", "elevation=terrain", "drainage=direction", "accumulation=accumulation")
  export <- function(map, type) {
    out <- file.path(scratch, paste0(map, ".tif"))
    grass("r.out.gdal", "-cm", paste0("input=", map), paste0("output=", out),
          paste0("type=", type), "createopt=COMPRESS=LZW")
    terra::rast(out)
  }
  hydrology <- export("direction", "Int16")
  direction <- terra::values(hydrology, mat = FALSE)
  accumulation <- terra::values(export("accumulation", "Float64"), mat = FALSE)

  static <- file.path(data_dir, "static")
  inventory <- read_registry_inventory(data_dir, repository)
  if (compare) {
    return(compare_outlet_sources(data_dir, terrain, inventory, hydrology,
                                  direction, accumulation, radius_m))
  }
  measured <- sf::st_transform(inventory, 25832)
  streams <- sf::st_read(file.path(static, "watercourses", "osm_waterways.gpkg"), "lines", quiet = TRUE)
  streams <- sf::st_transform(streams[streams$waterway %in% c("river", "stream", "canal", "drain", "ditch"), ], 25832)
  cases <- assign_outlets(measured, streams, hydrology, direction, accumulation, radius_m)

  assigned <- !is.na(cases$cell)
  if (!any(cases$outer_candidate)) stop("No downstream-most outlets found")
  sites <- cbind(inventory, cases)
  computed <- cbind(sf::st_drop_geometry(sites[assigned, ]),
                    as.data.frame(terra::xyFromCell(hydrology, cases$cell[assigned])))
  sites_on_grid <- sf::st_as_sf(computed, coords = c("x", "y"), crs = 25832, remove = FALSE)

  contact <- terra::focal(!is.na(elevation), w = 3, fun = "sum", fillvalue = 0) < 9
  candidates <- which(cases$outer_candidate)
  geometry <- lapply(unique(cases$cell[candidates]), function(cell) {
    xy <- terra::xyFromCell(hydrology, cell)
    name <- paste0("catchment_", cell)
    grass("r.water.outlet", "input=direction", paste0("output=", name),
          paste0("coordinates=", paste(format(xy, scientific = FALSE, trim = TRUE), collapse = ",")))
    mask <- export(name, "Byte") == 1
    count <- terra::global(mask, "sum", na.rm = TRUE)[1, 1]
    if (!is.finite(count) || count == 0) stop("Empty catchment at outlet ", cell)
    touches <- terra::global(mask & contact, "sum", na.rm = TRUE)[1, 1] > 0
    polygon <- terra::as.polygons(terra::ifel(mask, 1, NA), values = FALSE)
    sf::st_sf(cell = cell, basin_cells = count, area_km2 = count * prod(terra::res(elevation)) / 1e6,
              touches_terrain_edge = touches, geometry = sf::st_geometry(sf::st_as_sf(polygon)))
  })
  catchments <- do.call(rbind, geometry)
  catchments <- sf::st_make_valid(catchments)
  catchments <- merge(catchments, sf::st_drop_geometry(sites[candidates, ]), by = "cell")
  catchments$coverage_open <- catchments$touches_terrain_edge | catchments$upstream_may_extend
  catchments$accumulation_difference <- catchments$basin_cells - catchments$accumulation_cells
  catchments$terrain_source <- terrain

  initial <- sf::st_read(file.path(static, "acquisition_extent.gpkg"), quiet = TRUE)
  boxes <- c(sf::st_geometry(initial), sf::st_transform(sf::st_geometry(catchments), 4326))
  extent <- sf::st_sf(
    coverage_open = any(catchments$coverage_open),
    outlet_review_open = any(cases$review != "") || any(catchments$accumulation_difference != 0),
    geometry = sf::st_as_sfc(sf::st_bbox(boxes))
  )
  # One domain per Burgwald tributary down to its mouth, sites as internal gauges (systems.R).
  hydraulic <- terra::ext(terra::rast(file.path(static, "terrain", "dgm_1m.tif")))
  mouths <- tributary_mouths(cases, sites, streams, hydrology, direction, accumulation)
  tributaries <- tributary_catchments(mouths, sites_on_grid, hydrology, export, contact,
                                      c(hydraulic$xmin, hydraulic$xmax, hydraulic$ymin, hydraulic$ymax))

  output_dir <- file.path(data_dir, "derived", "catchments")
  dir.create(output_dir, recursive = TRUE, showWarnings = FALSE)
  temporary <- tempfile("delineation-", tmpdir = output_dir, fileext = ".gpkg")
  on.exit(unlink(temporary), add = TRUE)
  sf::st_write(sites, temporary, "measurement_sites", quiet = TRUE)
  sf::st_write(sites_on_grid, temporary, "calculation_cells", quiet = TRUE)
  sf::st_write(catchments, temporary, "candidate_catchments", quiet = TRUE)
  sf::st_write(extent, temporary, "candidate_acquisition_extent", quiet = TRUE)
  if (!is.null(tributaries)) sf::st_write(tributaries, temporary, "tributary_catchments", quiet = TRUE)
  utils::write.csv(mouths, file.path(output_dir, "tributary_mouths.csv"), row.names = FALSE)
  output <- file.path(output_dir, "delineation.gpkg")
  if (!file.rename(temporary, output)) stop("Could not publish ", output)
  message(nrow(sites), " measurement sites, ", sum(assigned), " calculation cells, ",
          length(candidates), " downstream-most sites, ", sum(catchments$coverage_open),
          " candidate catchments with open terrain coverage")
  if (!is.null(tributaries)) {
    for (i in seq_len(nrow(tributaries))) {
      b <- tributaries[i, ]
      m <- mouths[mouths$mouth_cell %in% b$mouth_cell, ][1, ]
      message(sprintf("tributary to %s from site %s: %.1f km2, mouth %.0f/%.0f, %.0f m below the site, joining branch %.1f km2 (mapped: %s), sites %s%s",
                      b$drainage_group, b$outer_sites, b$area_km2, b$x, b$y, b$mouth_distance_m,
                      m$joining_cells * prod(terra::res(hydrology)) / 1e6,
                      if (nzchar(m$mapped_at_mouth)) m$mapped_at_mouth else "none within 50 m",
                      b$inner_sites, if (nzchar(b$review)) paste0(" [", b$review, "]") else ""))
    }
  }
  other <- mouths[is.na(mouths$mouth_cell), ]
  for (i in seq_len(nrow(other))) message("site ", other$station_id[i], ": ", other$review[i])
  message(output)
}

arguments <- commandArgs(trailingOnly = TRUE)
if (length(arguments) && arguments[1] %in% c("--grass", "--grass-compare")) {
  stopifnot(length(arguments) == 3L)
  delineate(arguments[2], arguments[3], compare = arguments[1] == "--grass-compare")
} else {
  if (length(arguments) > 1L) stop("Usage: Rscript analysis/model_core/delineate.R [TERRAIN|--extend|--compare-networks]")
  repository <- dirname(dirname(dirname(script)))
  root <- file.path(dirname(repository), "burgwaldhydro-data")
  data_dir <- normalizePath(path.expand(Sys.getenv("BURGWALDHYDRO_DATA", root)), mustWork = TRUE)
  course <- path.expand(Sys.getenv("BURGWALDHYDRO_COURSE", "~/edu/R-courses/LV-19-d19-006-25-R"))
  default <- file.path(course, "data/productive/S2_features/hydrology/dem10m.sdat")
  expand <- identical(arguments, "--extend")
  compare <- identical(arguments, "--compare-networks")
  selected <- if (compare) network_comparison_terrain(data_dir) else {
    if (length(arguments) && !expand) arguments[1] else default
  }
  terrain <- normalizePath(selected, mustWork = TRUE)
  run <- function(terrain) {
    command <- c("--tmp-location", "EPSG:25832", "--exec", file.path(R.home("bin"), "Rscript"),
                 "--vanilla", script, if (compare) "--grass-compare" else "--grass", terrain, data_dir)
    status <- system2("grass", shQuote(command))
    if (status != 0L) quit(status = status)
  }
  run(terrain)
  if (expand) {
    options(warn = 1)
    acquisition <- file.path(repository, "analysis", "data_acquisition")
    source(file.path(acquisition, "precipitation", "download.R"))
    source(file.path(acquisition, "geodata", "extend_terrain.R"))
    output <- file.path(data_dir, "derived", "catchments", "delineation.gpkg")
    coverage <- function() sf::st_read(output, "candidate_acquisition_extent", quiet = TRUE)$coverage_open
    for (attempt in seq_len(2L)) {
      if (!coverage()) break
      terrain <- extend_terrain(terrain, data_dir)
      run(terrain)
    }
    if (coverage()) warning("Terrain coverage remains open after two extensions")
  }
}
