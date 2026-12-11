#!/usr/bin/env Rscript

script <- normalizePath(sub("^--file=", "", grep("^--file=", commandArgs(), value = TRUE)[1]))
source(file.path(dirname(script), "outlets.R"))
source(file.path(dirname(dirname(script)), "data_acquisition", "geodata", "extend_terrain.R"))

# Two headwater branches enter the middle reach, which flows east to the outlet.
direction <- rep(NA_integer_, 25)
direction[c(7, 12, 13, 14, 17)] <- c(7L, 8L, 8L, -8L, 1L)
stopifnot(identical(flow_path(7L, direction, 5L, 5L), c(7L, 13L, 14L)),
          identical(flow_path(17L, direction, 5L, 5L), c(17L, 13L, 14L)),
          identical(outer_outlets(c(7L, 12L, 14L, 17L, NA), direction, 5L, 5L),
                    c(FALSE, FALSE, TRUE, FALSE, FALSE)))

grid <- terra::rast(nrows = 5, ncols = 5, xmin = 0, xmax = 50, ymin = 0, ymax = 50,
                    crs = "EPSG:25832")
terra::values(grid) <- direction
site <- sf::st_sf(watercourse = "Test Creek", geometry = sf::st_sfc(sf::st_point(c(24, 31)), crs = 25832))
reach <- sf::st_sf(name = c("Test Creek", "Parallel Channel"),
                  geometry = sf::st_sfc(sf::st_linestring(rbind(c(0, 25), c(50, 25))),
                                        sf::st_linestring(rbind(c(0, 38), c(50, 38))), crs = 25832))
accumulation <- rep(NA_integer_, 25)
accumulation[c(7, 12, 13, 14, 17)] <- c(2L, 4L, 8L, 9L, 2L)
snap <- snap_outlet(site, reach, grid, direction, accumulation, 25)
stopifnot(snap$cell == 13L, snap$evidence == "named_watercourse",
          abs(snap$shift_m - sqrt(37)) < 1e-10,
          identical(as.numeric(sf::st_coordinates(site)), c(24, 31)))

tiles <- terrain_tile_catalog(c(491000, 494000, 5651000, 5654000), 0L)
stopifnot(nrow(tiles) == 1L, tiles$easting == 490000, tiles$northing == 5650000,
          grepl("SCALESIZE=E(500),N(500)", utils::URLdecode(tiles$url), fixed = TRUE))
message("Delineation tests passed")

args <- commandArgs(trailingOnly = TRUE)
if (length(args)) {
  stopifnot(length(args) == 1L)
  data_dir <- args[1]
  path <- file.path(data_dir, "derived", "catchments", "delineation.gpkg")
  inventory <- sf::st_read(file.path(data_dir, "static", "monitoring_network", "planned_stations.gpkg"), quiet = TRUE)
  measured <- sf::st_read(path, "measurement_sites", quiet = TRUE)
  computed <- sf::st_read(path, "calculation_cells", quiet = TRUE)
  catchments <- sf::st_read(path, "candidate_catchments", quiet = TRUE)
  extent <- sf::st_read(path, "candidate_acquisition_extent", quiet = TRUE)
  positions <- sf::st_transform(inventory[match(computed$source_row, inventory$source_row), ], 25832)
  distance <- as.numeric(sf::st_distance(computed, positions, by_element = TRUE))
  polygon_area <- as.numeric(sf::st_area(catchments)) / 1e6
  outlets <- computed[match(catchments$source_row, computed$source_row), ]
  hits <- sf::st_intersects(catchments, outlets)
  contains_outlet <- vapply(seq_along(hits), function(i) i %in% hits[[i]], logical(1))
  stopifnot(identical(sf::st_coordinates(inventory), sf::st_coordinates(measured)),
            identical(inventory$source_row, measured$source_row),
            all(abs(distance - computed$shift_m) < 1e-6), all(distance <= 100),
            nrow(catchments) == sum(measured$outer_candidate),
            all(catchments$area_km2 > 0), all(abs(catchments$area_km2 - polygon_area) < 1e-6),
            all(sf::st_is_valid(catchments)),
            all(contains_outlet),
            identical(extent$coverage_open, any(catchments$coverage_open)))
  message("Delineation data passed integration checks")
}
