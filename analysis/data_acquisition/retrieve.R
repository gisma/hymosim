#!/usr/bin/env Rscript

args <- commandArgs(trailingOnly = TRUE)
if (length(args) != 3L ||
    !args[1] %in% c("static", "elevation", "watercourses", "soils", "land-use", "stations", "radar", "icon-archive", "open-meteo", "satellite", "all")) {
  stop("Usage: Rscript analysis/data_acquisition/retrieve.R {static|elevation|watercourses|soils|land-use|stations|radar|icon-archive|open-meteo|satellite|all} START END",
       call. = FALSE)
}
start <- as.Date(args[2], format = "%Y-%m-%d")
end <- as.Date(args[3], format = "%Y-%m-%d")
if (anyNA(c(start, end)) || start >= end || !identical(as.character(c(start, end)), args[2:3])) {
  stop("Set START and END as ISO dates in increasing order. END is the UTC window boundary.",
       call. = FALSE)
}

path <- sub("^--file=", "", grep("^--file=", commandArgs(), value = TRUE)[1])
directory <- dirname(normalizePath(path))
repository <- dirname(dirname(directory))
data_dir <- path.expand(Sys.getenv("BURGWALDHYDRO_DATA",
                                   file.path(dirname(repository), "burgwaldhydro-data")))
course_dir <- path.expand(Sys.getenv("BURGWALDHYDRO_COURSE",
                                     ""))
network_dir <- path.expand(Sys.getenv("BURGWALDHYDRO_NETWORK", ""))
source(file.path(dirname(directory), "application.R"))
application <- application_settings()
if (length(application$bbox_wgs84) != 4L) stop("Application requires bbox_wgs84")
bbox <- setNames(as.numeric(application$bbox_wgs84), c("xmin", "ymin", "xmax", "ymax"))
Sys.setenv(TZ = "UTC", GDAL_PAM_ENABLED = "NO")

source(file.path(directory, "geodata", "seed.R"))
source(file.path(directory, "geodata", "soils.R"))
source(file.path(directory, "geodata", "extend_terrain.R"))
source(file.path(directory, "geodata", "elevation.R"))
source(file.path(directory, "geodata", "watercourses.R"))
source(file.path(directory, "geodata", "land_use.R"))
source(file.path(directory, "precipitation", "download.R"))
source(file.path(directory, "monitoring_network", "seed.R"))
source(file.path(directory, "monitoring_network", "registry.R"))
source(file.path(directory, "precipitation", "stations.R"))
source(file.path(directory, "precipitation", "radar.R"))
source(file.path(directory, "meteorology", "icon_archive.R"))
source(file.path(directory, "meteorology", "open_meteo.R"))
source(file.path(directory, "precipitation", "satellite.R"))

acquisition_bbox <- function() {
  extent <- file.path(data_dir, "static", "acquisition_extent.gpkg")
  if (file.exists(extent)) sf::st_bbox(sf::st_read(extent, quiet = TRUE)) else bbox
}

jobs <- list(static = function() seed_geodata(data_dir, course_dir, network_dir, bbox, repository),
             elevation = function() retrieve_elevation(data_dir, acquisition_bbox()),
             watercourses = function() {
               write_registry_extent(data_dir, repository, acquisition_bbox())
               retrieve_watercourses(data_dir, acquisition_bbox())
             },
             soils = function() retrieve_soils(data_dir, acquisition_bbox()),
             "land-use" = function() retrieve_land_use(data_dir, acquisition_bbox()),
             stations = function() retrieve_stations(data_dir, acquisition_bbox(), start, end),
             radar = function() retrieve_radar(data_dir, start, end),
             "icon-archive" = function() retrieve_icon_archive(data_dir, start, end),
             "open-meteo" = function() retrieve_open_meteo(data_dir, acquisition_bbox(), start, end),
             satellite = function() retrieve_satellite(data_dir, start, end))
optional <- c("elevation", "watercourses", "open-meteo",
              if (!nzchar(Sys.getenv("BURGWALDHYDRO_ICON_ARCHIVE"))) "icon-archive")
selected <- if (args[1] == "all") setdiff(names(jobs), optional) else args[1]
if (any(nzchar(Sys.getenv(c("METEODOCK_ARCHIVE", "BURGWALDHYDRO_METEO_ARCHIVE"))))) {
  legacy_weather <- c("stations", "radar", "icon-archive", "open-meteo")
  if (args[1] %in% legacy_weather) stop("Weather acquisition belongs to the configured shared archive.", call. = FALSE)
  selected <- setdiff(selected, legacy_weather)
}
failed <- vapply(selected, function(name) {
  tryCatch({
    jobs[[name]]()
    FALSE
  }, error = function(error) {
    message(name, ": ", conditionMessage(error))
    TRUE
  })
}, logical(1))
if (any(failed)) quit(status = 1L)
