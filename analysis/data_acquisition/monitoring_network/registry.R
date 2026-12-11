# Read a generated interface, never the former editable planning GeoPackage.
read_registry_inventory <- function(data_dir, repository) {
  projection <- file.path(repository, "station_management", "projections.py")
  output <- system2("python3", shQuote(c(projection, "--data", normalizePath(data_dir),
                                       "--kind", "model_sites")), stdout = TRUE)
  if (!is.null(attr(output, "status")) || length(output) != 1L || !file.exists(output)) {
    stop("Cannot export station registry; initialise and migrate it before preparing model geometry")
  }
  inventory <- read.csv(output, colClasses = c(site_id = "character", station_id = "character"),
                        na.strings = "", check.names = FALSE)
  if (!nrow(inventory)) stop("No georeferenced model reference sites in the station registry")
  sf::st_as_sf(inventory, coords = c("longitude", "latitude"), crs = 4326, remove = FALSE)
}

write_registry_extent <- function(data_dir, repository, bbox) {
  inventory <- read_registry_inventory(data_dir, repository)
  area <- sf::st_bbox(inventory)
  extent <- c(xmin = min(bbox[["xmin"]], area[["xmin"]]), ymin = min(bbox[["ymin"]], area[["ymin"]]),
              xmax = max(bbox[["xmax"]], area[["xmax"]]), ymax = max(bbox[["ymax"]], area[["ymax"]]))
  out <- file.path(data_dir, "static", "acquisition_extent.gpkg")
  dir.create(dirname(out), recursive = TRUE, showWarnings = FALSE)
  sf::st_write(sf::st_sf(kind = "acquisition_extent", geometry = sf::st_as_sfc(sf::st_bbox(extent, crs = sf::st_crs(4326)))),
               out, layer = "acquisition_extent", delete_layer = TRUE, quiet = TRUE)
}

check_registry_positions <- function(points, inventory) {
  if ("site_id" %in% names(points)) {
    index <- match(points$site_id, inventory$site_id)
  } else {
    key <- ifelse(is.na(points$station_id), paste0("planned-source-row-", points$source_row), points$station_id)
    reference <- ifelse(is.na(inventory$station_id), inventory$site_id, inventory$station_id)
    index <- match(key, reference)
  }
  if (anyNA(index) || anyNA(points$longitude) || anyNA(points$latitude) ||
      any(points$longitude != inventory$longitude[index] | points$latitude != inventory$latitude[index])) {
    stop("Model positions differ from the station registry; rerun delineate.R before building domains")
  }
  for (field in c("watercourse", "drainage_group")) {
    actual <- as.character(points[[field]])
    expected <- as.character(inventory[[field]][index])
    actual[is.na(actual)] <- ""
    expected[is.na(expected)] <- ""
    if (any(actual != expected)) stop("Model site context differs from the station registry; rerun delineate.R")
  }
}
