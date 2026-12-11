#!/usr/bin/env Rscript
# Model domains and gauge catchments at a chosen grid resolution (10, 5, 2 or 1 m).
#
#   Rscript analysis/model_core/domains.R 5          # default resolution 5 m
#   Rscript analysis/model_core/domains.R 10 108     # only the domain that contains site 108
#
# Input: the 10 m screening in derived/catchments/ (delineate.R): tributary_catchments,
# tributary_mouths.csv, calculation_cells, candidate_catchments, and static/catchments/holds.csv.
# A domain is a Burgwald tributary down to its mouth into the receiving stream; a site that lies
# on the receiving river itself keeps its own catchment. Held catchments are skipped.
#
# For every domain:
#   1. HVBG DGM1 (1 m, WCS, cached in raw/hvbg/dgm1_wcs_1m) over the 10 m domain envelope plus
#      300 m, averaged to the resolution, on a grid aligned to multiples of 10 m:
#      derived/r<R>m/terrain/<domain>.tif (+ <domain>_sources.csv).
#   2. GRASS r.watershed -s on that terrain; the 10 m mouth and every gauge are snapped to the cell
#      with the largest accumulation within 15 m (1.5 cells of the 10 m screening).
#   3. r.water.outlet at the mouth gives the domain; at every gauge inside, its gauge catchment.
# Output: derived/r<R>m/catchments/domains.gpkg (layers domains, gauge_catchments, gauges) and
# domains.csv. A domain that touches its terrain edge is flagged: enlarge the buffer and rerun.

script <- normalizePath(sub("^--file=", "", grep("^--file=", commandArgs(), value = TRUE)[1]))
here <- dirname(script)
repository <- dirname(dirname(here))
acquisition <- file.path(repository, "analysis", "data_acquisition")
source(file.path(acquisition, "precipitation", "download.R"))
source(file.path(acquisition, "geodata", "extend_terrain.R"))
source(file.path(acquisition, "monitoring_network", "registry.R"))

RESOLUTIONS <- c(10L, 5L, 2L, 1L)
SNAP_M <- 15
BUFFER_M <- 300

grass <- function(module, ...) {
  status <- system2(module, shQuote(c(..., "--quiet", "--overwrite")))
  if (status != 0L) stop(module, " failed with status ", status)
}

domain_table <- function(data_dir) {
  catchments <- file.path(data_dir, "derived", "catchments")
  gpkg <- file.path(catchments, "delineation.gpkg")
  tributaries <- sf::st_read(gpkg, "tributary_catchments", quiet = TRUE)
  candidates <- sf::st_read(gpkg, "candidate_catchments", quiet = TRUE)
  cells <- sf::st_read(gpkg, "calculation_cells", quiet = TRUE)
  check_registry_positions(cells, read_registry_inventory(data_dir, repository))
  mouths <- utils::read.csv(file.path(catchments, "tributary_mouths.csv"), colClasses = c(station_id = "character"))
  holds_file <- file.path(data_dir, "static", "catchments", "holds.csv")
  held <- if (file.exists(holds_file)) utils::read.csv(holds_file, colClasses = "character")$station_id else character()
  first <- function(text) trimws(strsplit(text, ",")[[1]])
  domains <- lapply(seq_len(nrow(tributaries)), function(i) {
    outer <- first(tributaries$outer_sites[i])
    if (all(outer %in% held)) return(NULL)
    lowest <- outer[1]
    site <- cells[cells$station_id == lowest, ][1, ]
    sf::st_sf(domain_id = paste0("t", gsub("[^A-Za-z0-9]+", "_", paste(outer, collapse = "_"))),
              name = as.character(site$watercourse), kind = "tributary",
              drainage_group = tributaries$drainage_group[i], mouth_x = tributaries$x[i],
              mouth_y = tributaries$y[i], outer_sites = tributaries$outer_sites[i],
              geometry = sf::st_geometry(tributaries[i, ]))
  })
  on_river <- mouths$station_id[mouths$review == "on_receiving_river"]
  for (station in setdiff(on_river, held)) {
    basin <- candidates[candidates$station_id == station, ][1, ]
    site <- cells[cells$station_id == station, ][1, ]
    domains[[length(domains) + 1L]] <- sf::st_sf(
      domain_id = paste0("s", gsub("[^A-Za-z0-9]+", "_", station)), name = as.character(site$watercourse),
      kind = "on_receiving_river", drainage_group = basin$drainage_group, mouth_x = site$x,
      mouth_y = site$y, outer_sites = station, geometry = sf::st_geometry(basin))
  }
  domains <- do.call(rbind, Filter(Negate(is.null), domains))
  list(domains = domains, cells = cells)
}

domain_terrain <- function(data_dir, domain, resolution, output) {
  box <- sf::st_bbox(domain)
  extent <- c(floor((box[["xmin"]] - BUFFER_M) / 10) * 10, ceiling((box[["xmax"]] + BUFFER_M) / 10) * 10,
              floor((box[["ymin"]] - BUFFER_M) / 10) * 10, ceiling((box[["ymax"]] + BUFFER_M) / 10) * 10)
  inputs <- fetch_terrain_tiles(extent, data_dir, 0L, 2000L, 1L, "dgm1")
  dem <- terra::crop(terra::vrt(inputs$paths), terra::ext(extent), snap = "near")
  if (resolution > 1L) dem <- terra::aggregate(dem, fact = resolution, fun = "mean", na.rm = FALSE)
  dir.create(dirname(output), recursive = TRUE, showWarnings = FALSE)
  terra::writeRaster(dem, output, overwrite = TRUE, datatype = "FLT4S",
                     gdal = c("COMPRESS=DEFLATE", "TILED=YES", "BIGTIFF=IF_SAFER"))
  sources <- inputs$tiles
  sources$aggregation <- sprintf("mean of %d x %d DGM1 cells", resolution, resolution)
  utils::write.csv(sources, sub("\\.tif$", "_sources.csv", output), row.names = FALSE)
  output
}

snap_cell <- function(accumulation, x, y) {
  window <- terra::crop(accumulation, terra::ext(x - SNAP_M, x + SNAP_M, y - SNAP_M, y + SNAP_M), snap = "out")
  values <- abs(terra::values(window, mat = FALSE))
  if (!length(values) || all(is.na(values))) stop("No terrain cell near ", x, "/", y)
  terra::xyFromCell(window, which.max(values))[1, ]
}

basin <- function(name, xy, export, resolution) {
  grass("r.water.outlet", "input=direction", paste0("output=", name),
        paste0("coordinates=", paste(format(xy, scientific = FALSE, trim = TRUE), collapse = ",")))
  mask <- export(name, "Byte") == 1
  values <- terra::as.matrix(mask, wide = TRUE)
  values[is.na(values)] <- FALSE
  touches <- any(values[1, ], values[nrow(values), ], values[, 1], values[, ncol(values)])
  count <- sum(values)
  polygon <- sf::st_as_sf(terra::as.polygons(terra::ifel(mask, 1, NA), values = FALSE))
  list(geometry = sf::st_geometry(sf::st_union(polygon)), cells = count,
       area_km2 = count * resolution^2 / 1e6, touches_edge = touches)
}

run <- function(data_dir, resolution, only = NULL) {
  table <- domain_table(data_dir)
  domains <- table$domains
  cells <- table$cells
  branch <- file.path(data_dir, "derived", sprintf("r%dm", resolution))
  scratch <- tempfile("burgwald-domains-")
  dir.create(scratch)
  on.exit(unlink(scratch, recursive = TRUE), add = TRUE)
  out_domains <- list(); out_gauges <- list(); out_points <- list()
  for (i in seq_len(nrow(domains))) {
    d <- domains[i, ]
    inside <- cells[lengths(sf::st_within(cells, d)) > 0, ]
    if (!is.null(only) && !(only %in% inside$station_id)) next
    terrain <- domain_terrain(data_dir, d, resolution, file.path(branch, "terrain", paste0(d$domain_id, ".tif")))
    grass("r.in.gdal", paste0("input=", terrain), "output=terrain")
    grass("g.region", "raster=terrain")
    grass("r.watershed", "-s", "elevation=terrain", "drainage=direction", "accumulation=accumulation", "memory=4000")
    export <- function(map, type) {
      out <- file.path(scratch, paste0(map, "_", i, ".tif"))   # distinct file per domain
      grass("r.out.gdal", "-cm", paste0("input=", map), paste0("output=", out), paste0("type=", type),
            "createopt=COMPRESS=LZW")
      terra::rast(out)
    }
    accumulation <- export("accumulation", "Float64")
    mouth <- snap_cell(accumulation, d$mouth_x, d$mouth_y)
    b <- basin(paste0("domain_", i), mouth, export, resolution)
    out_domains[[length(out_domains) + 1L]] <- sf::st_sf(
      domain_id = d$domain_id, name = d$name, kind = d$kind, drainage_group = d$drainage_group,
      resolution_m = resolution, mouth_x = mouth[1], mouth_y = mouth[2], cells = b$cells,
      area_km2 = b$area_km2, touches_terrain_edge = b$touches_edge,
      gauges = paste(sort(inside$station_id), collapse = ","), terrain = terrain, geometry = b$geometry)
    for (j in seq_len(nrow(inside))) {
      g <- inside[j, ]
      xy <- snap_cell(accumulation, g$x, g$y)
      gb <- basin(paste0("gauge_", i, "_", j), xy, export, resolution)
      out_gauges[[length(out_gauges) + 1L]] <- sf::st_sf(
        station_id = g$station_id, domain_id = d$domain_id, watercourse = g$watercourse, resolution_m = resolution,
        cell_x = xy[1], cell_y = xy[2], cells = gb$cells, area_km2 = gb$area_km2, geometry = gb$geometry)
      out_points[[length(out_points) + 1L]] <- sf::st_sf(
        station_id = g$station_id, domain_id = d$domain_id, resolution_m = resolution, shift_m = sqrt(sum((xy - c(g$x, g$y))^2)),
        geometry = sf::st_sfc(sf::st_point(xy), crs = 25832))
    }
    message(sprintf("%s (%s): %.2f km2 at %d m, %d gauges%s", d$domain_id, d$name, b$area_km2, resolution,
                    nrow(inside), if (b$touches_edge) " [touches terrain edge]" else ""))
  }
  if (!length(out_domains)) stop("No domain selected")
  target <- file.path(branch, "catchments")
  dir.create(target, recursive = TRUE, showWarnings = FALSE)
  temporary <- tempfile("domains-", tmpdir = target, fileext = ".gpkg")
  sf::st_write(do.call(rbind, out_domains), temporary, "domains", quiet = TRUE)
  if (length(out_gauges)) {
    sf::st_write(do.call(rbind, out_gauges), temporary, "gauge_catchments", quiet = TRUE)
    sf::st_write(do.call(rbind, out_points), temporary, "gauges", quiet = TRUE)
  }
  output <- file.path(target, if (is.null(only)) "domains.gpkg" else paste0("domains_", only, ".gpkg"))
  if (!file.rename(temporary, output)) stop("Could not publish ", output)
  utils::write.csv(sf::st_drop_geometry(do.call(rbind, out_domains)), sub("\\.gpkg$", ".csv", output), row.names = FALSE)
  message(output)
}

arguments <- commandArgs(trailingOnly = TRUE)
if (length(arguments) && arguments[1] == "--grass") {
  run(arguments[2], as.integer(arguments[3]), if (length(arguments) > 3L) arguments[4] else NULL)
} else {
  resolution <- if (length(arguments)) as.integer(arguments[1]) else 5L
  if (!resolution %in% RESOLUTIONS) stop("Resolution must be one of ", paste(RESOLUTIONS, collapse = ", "), " m")
  root <- file.path(dirname(repository), "burgwaldhydro-data")
  data_dir <- normalizePath(path.expand(Sys.getenv("BURGWALDHYDRO_DATA", root)), mustWork = TRUE)
  command <- c("--tmp-location", "EPSG:25832", "--exec", file.path(R.home("bin"), "Rscript"), "--vanilla",
               script, "--grass", data_dir, resolution, if (length(arguments) > 1L) arguments[2])
  status <- system2("grass", shQuote(command))
  if (status != 0L) quit(status = status)
}
