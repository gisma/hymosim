# Compare the effect of the mapped stream source on the provisional outlet assignments.

network_comparison_terrain <- function(data_dir) {
  folder <- file.path(data_dir, "static", "terrain")
  if (!file.exists(file.path(folder, "dgm1_sources.csv"))) {
    stop("Acquire primary-source HVBG elevation first")
  }
  dgm <- terra::rast(file.path(folder, "dgm_1m.tif"))
  if (!terra::same.crs(dgm, "EPSG:25832") || !all(terra::res(dgm) == 1)) {
    stop("Expected the native one-metre HVBG grid in EPSG:25832")
  }
  bounds <- as.vector(terra::ext(dgm))
  grid_m <- 10
  aligned <- grid_m * c(ceiling(bounds[1] / grid_m), floor(bounds[2] / grid_m),
                       ceiling(bounds[3] / grid_m), floor(bounds[4] / grid_m))
  output <- file.path(data_dir, "derived", "catchments", "comparison_dem_10m.tif")
  dir.create(dirname(output), recursive = TRUE, showWarnings = FALSE)
  scratch <- tempfile("comparison-dem-", tmpdir = dirname(output), fileext = ".tif")
  on.exit(unlink(scratch), add = TRUE)
  terra::aggregate(terra::crop(dgm, terra::ext(aligned)), fact = grid_m, fun = "mean",
                   filename = scratch, gdal = c("COMPRESS=DEFLATE", "TILED=YES"))
  if (!file.rename(scratch, output)) stop("Could not publish the comparison terrain")
  output
}

compare_outlet_sources <- function(data_dir, terrain, inventory, hydrology,
                                   direction, accumulation, radius_m) {
  sites <- sf::st_transform(inventory, 25832)
  if (anyDuplicated(sites$station_id)) stop("Duplicate measurement sites")
  streams_dir <- file.path(data_dir, "static", "watercourses")
  files <- c(atkis = "atkis_waterways.gpkg", osm = "osm_waterways.gpkg")
  networks <- lapply(files, function(file) {
    sf::st_transform(sf::st_read(file.path(streams_dir, file), "lines", quiet = TRUE), 25832)
  })
  candidates <- lapply(networks, function(streams) {
    if (!nrow(streams)) stop("An empty stream network cannot be compared")
    nearest <- sf::st_nearest_feature(sites, streams)
    distance <- sf::st_distance(sites, streams[nearest, ], by_element = TRUE)
    result <- assign_outlets(sites, streams, hydrology, direction, accumulation, radius_m)
    position <- terra::xyFromCell(hydrology, result$cell)
    result$easting <- position[, 1]
    result$northing <- position[, 2]
    result$nearest_feature <- streams$source_id[nearest]
    result$nearest_name <- streams$name[nearest]
    result$nearest_distance_m <- as.numeric(distance)
    result
  })
  atkis <- candidates$atkis
  osm <- candidates$osm
  both <- !is.na(atkis$cell) & !is.na(osm$cell)
  result <- data.frame(station_id = sites$station_id, watercourse = sites$watercourse,
    original_longitude = sites$longitude, original_latitude = sites$latitude,
    candidate_either = atkis$outer_candidate | osm$outer_candidate,
    outer_status_differs = atkis$outer_candidate != osm$outer_candidate,
    cell_relation = ifelse(both, ifelse(atkis$cell == osm$cell, "same_cell", "different_cell"),
      ifelse(is.na(atkis$cell) & is.na(osm$cell), "both_unassigned", "one_unassigned")),
    cell_separation_m = sqrt((atkis$easting - osm$easting)^2 + (atkis$northing - osm$northing)^2))
  for (provider in names(candidates)) {
    fields <- candidates[[provider]]
    names(fields) <- paste(provider, names(fields), sep = "_")
    result <- cbind(result, fields)
  }

  folder <- file.path(data_dir, "derived", "catchments")
  temporary <- tempfile("watercourse-comparison-", tmpdir = folder, fileext = ".gpkg")
  on.exit(unlink(temporary), add = TRUE)
  sf::st_write(sf::st_sf(result, geometry = sf::st_geometry(sites)), temporary,
               "measurement_sites", quiet = TRUE)
  for (provider in names(candidates)) {
    fields <- candidates[[provider]]
    selected <- !is.na(fields$cell)
    if (any(selected)) {
      points <- sf::st_as_sf(cbind(station_id = sites$station_id[selected], fields[selected, ]),
                             coords = c("easting", "northing"), crs = 25832, remove = FALSE)
      sf::st_write(points, temporary, paste0(provider, "_calculation_cells"), quiet = TRUE)
    }
  }
  output <- file.path(folder, "watercourse_comparison.gpkg")
  if (!file.rename(temporary, output)) stop("Could not publish the watercourse comparison")
  write.csv(result, file.path(folder, "watercourse_comparison.csv"), row.names = FALSE, na = "")
  write.csv(data.frame(terrain = if (startsWith(terrain, paste0(data_dir, "/")))
               substring(terrain, nchar(data_dir) + 2L) else terrain,
    elevation_sources = "static/terrain/dgm1_sources.csv",
    watercourse_sources = "static/watercourses/sources.csv",
    station_sources = "static/monitoring_network/sources.csv",
    radius_m = radius_m),
    file.path(folder, "watercourse_comparison_sources.csv"), row.names = FALSE)
  message(nrow(result), " measurement sites, ", sum(result$candidate_either),
          " provisional outer sites under either source, ", sum(result$outer_status_differs),
          " with a source-dependent outer status")
  message(output)
  invisible(output)
}
