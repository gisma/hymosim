#!/usr/bin/env Rscript

path <- sub("^--file=", "", grep("^--file=", commandArgs(), value = TRUE)[1])
directory <- dirname(normalizePath(path))
source(file.path(directory, "geodata", "seed.R"))
source(file.path(directory, "geodata", "extend_terrain.R"))
source(file.path(directory, "geodata", "watercourses.R"))
source(file.path(directory, "monitoring_network", "seed.R"))
source(file.path(directory, "precipitation", "stations.R"))
source(file.path(directory, "precipitation", "radar.R"))
source(file.path(directory, "meteorology", "icon_archive.R"))
source(file.path(directory, "meteorology", "open_meteo.R"))
source(file.path(directory, "precipitation", "satellite.R"))

start <- as.Date("2025-11-28")
end <- as.Date("2026-11-28")
links <- c("RW-20251127.tar.gz", "RW-hdf5-20251128.tar.gz", "RW-20251128.tar.gz",
           "RW-hdf5-261127.tar.gz", "RW-20261128.tar.gz")
rw <- radar_archive("https://example.test/", links, "RW", start, end)
stopifnot(identical(rw$file, links[c(3, 4)]))
stopifnot(nrow(radar_archive("https://example.test/", links, "YW", start, end)) == 0L)
live_links <- c("raa01-rw_10000-2611270030-dwd---bin.hdf5",
                "raa01-rw_10000-2611270050-dwd---bin.hdf5",
                "raa01-rw_10000-2611280050-dwd---bin.hdf5")
live <- live_radar_catalog("https://example.test/", live_links, "RW", end - 1)
stopifnot(identical(live$file, live_links[2]))

archive_links <- c("5minutenwerte_nieder_00020_20251001_20251031_hist.zip",
                   "5minutenwerte_nieder_00020_20251101_20251130_hist.zip",
                   "5minutenwerte_nieder_00021_20251101_20251130_hist.zip")
archives <- station_archives("https://example.test/", archive_links, "00020", start, end, "historical")
stopifnot(identical(archives$file, archive_links[2]))
stopifnot(nrow(station_archives("https://example.test/", archive_links, "00021", start, end, "recent")) == 0L)

stamp <- as.POSIXct("2025-11-28 00:05:00", tz = "UTC")
rows <- data.table::data.table(station_id = c("00020", "00020", "00021", "00021"),
                               interval_end = rep(stamp, 4),
                               precipitation_mm = c(1, 2, NA_real_, 0),
                               type = rep(c("historical", "recent"), 2))
unique_rows <- merge_station_rows(rows)
stopifnot(identical(unique_rows$precipitation_mm, c(1, 0)))

filters <- icon_archive_filters(as.Date("2026-11-30"), as.Date("2026-12-02"))
stopifnot("--include=/data/2026/11/2026-11-30/***" %in% filters,
          "--include=/data/2026/12/2026-12-01/***" %in% filters,
          !"--include=/data/2026/12/2026-12-02/***" %in% filters,
          "--include=/provenance/2026-12-01.jsonl" %in% filters,
          identical(tail(filters, 1), "--exclude=*"))

months <- open_meteo_months(as.Date("2022-11-01"), as.Date("2023-01-15"), as.Date("2026-12-01"))
stopifnot(identical(months$month, c("2022-11", "2022-12", "2023-01")),
          months$from[1] == as.Date("2022-11-24"), months$to[3] == as.Date("2023-01-31"),
          identical(months$final, c(TRUE, TRUE, TRUE)))
partial <- open_meteo_months(as.Date("2026-11-01"), as.Date("2026-11-03"), as.Date("2026-12-10"))
stopifnot(partial$from == as.Date("2026-11-01"), partial$to == as.Date("2026-11-30"), partial$final)
recent <- open_meteo_months(as.Date("2026-11-01"), as.Date("2026-12-02"), as.Date("2026-12-01"))
stopifnot(recent$to[1] == as.Date("2026-11-30"), !recent$final[1])
url <- open_meteo_url(data.frame(latitude = c(50.9, 51), longitude = c(8.8, 8.9)),
                      as.Date("2026-11-01"), as.Date("2026-11-30"), c("temperature_2m", "precipitation"))
stopifnot(grepl("latitude=50.9,51&longitude=8.8,8.9", url, fixed = TRUE),
          grepl("models=dwd_icon_d2&cell_selection=nearest", url, fixed = TRUE))

stopifnot(abs(open_meteo_calls(137, 22, 31) - 137 * 2.2 * 31 / 7) < 1e-9,
          open_meteo_calls(1, 5, 3) == 1)

local({
  data_dir <- tempfile("open-meteo-test-")
  on.exit(unlink(data_dir, recursive = TRUE))
  target <- file.path(data_dir, "raw", "open-meteo", "icon_d2")
  dir.create(target, recursive = TRUE)
  points <- data.frame(cell_index = 1L, latitude = 51, longitude = 9)
  from <- as.Date("2022-11-24")
  end <- as.Date("2022-12-01")
  times <- format(seq(as.POSIXct(from), as.POSIXct(end) - 3600, by = "hour"),
                  "%Y-%m-%dT%H:%M", tz = "UTC")
  point <- list(latitude = 51, longitude = 9, elevation = 0, utc_offset_seconds = 0,
                hourly_units = as.list(open_meteo_units),
                hourly = c(list(time = times), setNames(rep(list(rep(1, 168)), 22), names(open_meteo_units))))
  partial_point <- point
  partial_point$hourly$time <- times[1]
  partial_path <- file.path(target, "2022-11.json.gz")
  connection <- gzfile(partial_path, "wb")
  writeLines(jsonlite::toJSON(partial_point, auto_unbox = TRUE), connection)
  close(connection)
  partial_size <- file.info(partial_path)$size
  retrieve <- retrieve_open_meteo
  environment(retrieve) <- environment()
  open_meteo_points <- function(...) points
  payload <- partial_point
  calls <- 0L
  open_meteo_fetch <- function(...) {
    calls <<- calls + 1L
    list(status_code = 200L, content = charToRaw(jsonlite::toJSON(payload, auto_unbox = TRUE)))
  }
  suppressWarnings(retrieve(data_dir, NULL, from, end))
  coverage <- file.path(target, "coverage", "2022-11.json")
  stopifnot(calls == 1L, !file.exists(coverage), file.info(partial_path)$size == partial_size)
  payload <- point
  retrieve(data_dir, NULL, from, end)
  record <- jsonlite::read_json(coverage)
  stopifnot(calls == 2L, record$complete, record$hours == 168L, record$from == "2022-11-24")
  unlink(coverage)
  retrieve(data_dir, NULL, from, end)
  stopifnot(calls == 2L, file.exists(coverage))  # valid legacy files are verified without a request
  retrieve(data_dir, NULL, from, end)
  stopifnot(calls == 2L)
  log <- read.csv(file.path(target, "requests.csv"))
  stopifnot(identical(log$hours_received, c(1L, 168L)), nzchar(log$detail[1]))
  duplicate <- point
  duplicate$hourly$time[2] <- times[1]
  wrong_units <- point
  wrong_units$hourly_units$precipitation <- "in"
  wrong_point <- point
  wrong_point$latitude <- 52
  chunk <- open_meteo_months(from, end)
  for (invalid in list(duplicate, wrong_units, wrong_point)) {
    stopifnot(nzchar(open_meteo_validate(invalid, points, chunk)$detail))
  }
})

cmorph_page <- paste0(
  '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/"><IsTruncated>false</IsTruncated>',
  '<Contents><Key>data/hourly/0.25deg/2026/01/01/CMORPH_V1.0_ADJ_0.25deg-HLY_2026010100.nc</Key>',
  '<Size>200000</Size></Contents></ListBucketResult>'
)
cmorph <- cmorph_catalog_page(cmorph_page, as.POSIXct(start, tz = "UTC"), as.POSIXct(end, tz = "UTC"))
stopifnot(nrow(cmorph) == 1L, cmorph$bytes == 200000,
          as.numeric(cmorph$interval_end) - as.numeric(cmorph$interval_start) == 3600)
stopifnot(nrow(cmorph_catalog_page("<ListBucketResult/>", as.POSIXct(start, tz = "UTC"),
                                  as.POSIXct(end, tz = "UTC"))) == 0L)

bbox <- c(xmin = 8.70, ymin = 50.85, xmax = 9.00, ymax = 51.05)
stopifnot(identical(bb_union(bbox, c(xmin = 8.65, ymin = 50.9, xmax = 8.95, ymax = 51.03)),
                    c(xmin = 8.65, ymin = 50.85, xmax = 9.00, ymax = 51.05)))
extent_m <- c(487985, 488015, 5637650, 5637675)
dgm <- terrain_tile_catalog(extent_m, 0L, 100L, 1L, "dgm1")
dom <- terrain_tile_catalog(extent_m, 0L, 100L, 1L, "dom1")
stopifnot(identical(dgm$easting, c(487900, 488000)),
          identical(dgm$northing, c(5637600, 5637600)),
          identical(dom$easting, dgm$easting),
          all(grepl("COVERAGEID=he_dgm1&", dgm$url, fixed = TRUE)),
          all(grepl("COVERAGEID=dom1&", dom$url, fixed = TRUE)),
          all(endsWith(dgm$url, curl::curl_escape("E(100),N(100)"))))
extension <- terrain_tile_catalog(extent_m, 0L)
stopifnot(identical(extension$file, "dgm1_wcs_10m_485000_5635000.tif"),
          all(endsWith(extension$url, curl::curl_escape("E(500),N(500)"))))
atk_name <- function(value, status = NULL) {
  list(GeographicalName = list(spelling = list(SpellingOfName = list(text = value)),
                              nameStatus = if (!is.null(status)) list(href = status) else NULL))
}
stopifnot(is.na(atk_watercourse_name(list())),
          identical(atk_watercourse_name(list(geographicalName = list(atk_name("Alternate")))), "Alternate"),
          identical(atk_watercourse_name(list(geographicalName = list(
            atk_name("Alternate"), atk_name("Official", "https://example.test/status/official")))), "Official"))
message("Acquisition tests passed")

dates <- commandArgs(trailingOnly = TRUE)
if (length(dates)) {
  stopifnot(length(dates) == 2L)
  from <- as.Date(dates[1])
  until <- as.Date(dates[2])
  repository <- dirname(dirname(directory))
  data_dir <- path.expand(Sys.getenv("BURGWALDHYDRO_DATA",
                                     file.path(dirname(repository), "burgwaldhydro-data")))
  Sys.setenv(TZ = "UTC", GDAL_PAM_ENABLED = "NO")
  stations <- sf::st_read(file.path(data_dir, "static/monitoring_network/planned_stations.gpkg"), quiet = TRUE)
  area <- sf::st_read(file.path(data_dir, "static/acquisition_extent.gpkg"), quiet = TRUE)
  stopifnot(nrow(stations) > 0L, all(lengths(sf::st_intersects(stations, area)) == 1L))
  map <- file.path(data_dir, "raw/mikrotik-burgwald/public_station_map.html")
  if (file.exists(map)) {
    online_inventory <- read_station_map(map)
    stopifnot(isTRUE(all.equal(sort(online_inventory$East), sort(stations$longitude))),
              isTRUE(all.equal(sort(online_inventory$North), sort(stations$latitude))))
  }
  for (file in c("dgm_1m.tif", "dom_1m.tif")) {
    terrain <- terra::rast(file.path(data_dir, "static/terrain", file))
    heights <- terra::extract(terrain, terra::project(terra::vect(stations), terra::crs(terrain)))
    stopifnot(all(is.finite(heights[[2]])))
  }
  for (file in c("land_use/alkis_land_use.gpkg", "soils/soil_groups.gpkg",
                 "soils/field_capacity_1m.gpkg", "soils/available_field_capacity_1m.gpkg")) {
    features <- sf::st_read(file.path(data_dir, "static", file), quiet = TRUE)
    stopifnot(nrow(features) > 0L, !is.na(sf::st_crs(features)))
  }

  filename <- file.path(data_dir, "observations/dwd_stations_5min",
                        sprintf("%s_%s", from, until), "precipitation.csv.gz")
  observations <- data.table::fread(filename, colClasses = list(character = "station_id"))
  stopifnot(nrow(observations) > 0L, any(!is.na(observations$quality_flag)),
            data.table::uniqueN(observations, by = c("station_id", "interval_end")) == nrow(observations),
            min(observations$interval_start) >= as.POSIXct(from, tz = "UTC"),
            max(observations$interval_end) <= as.POSIXct(until, tz = "UTC"),
            all(as.numeric(observations$interval_end) - as.numeric(observations$interval_start) == 300),
            all(is.na(observations$precipitation_mm) | observations$precipitation_mm >= 0))
  for (product in c("rw", "yw")) {
    directory <- file.path(data_dir, "raw/dwd/radolan", product)
    coverage <- read.csv(file.path(directory, sprintf("coverage_%s_%s.csv", from, until)))
    files <- coverage$file[coverage$downloaded]
    stopifnot(identical(as.character(coverage$date), as.character(seq(from, until - 1L, by = "day"))),
              length(files) > 0L, all(file.size(file.path(directory, files)) > 0))
    for (file in unique(c(head(files, 1L), tail(files, 1L)))) {
      stopifnot(length(utils::untar(file.path(directory, file), list = TRUE)) > 0L)
    }
    live_file <- file.path(directory, sprintf("live_coverage_%s_%s.csv", from, until))
    if (file.exists(live_file)) {
      live <- read.csv(live_file, colClasses = c(timestamp_utc = "character"))
      live <- live[live$downloaded, ]
      stopifnot(all(live$date %in% coverage$date[!coverage$downloaded]),
                !anyDuplicated(live$timestamp_utc),
                all(file.size(file.path(directory, "live", live$file)) > 0))
      if (product == "rw") stopifnot(all(endsWith(live$timestamp_utc, "50")))
    }
  }
  satellite <- file.path(data_dir, "raw/noaa/cmorph_hourly")
  inventory <- file.path(satellite, sprintf("coverage_%s_%s.csv", from, until))
  if (file.exists(inventory)) {
    coverage <- data.table::fread(inventory)
    files <- coverage[downloaded == TRUE]
    paths <- file.path(satellite, format(files$interval_start, "%Y-%m", tz = "UTC"), files$file)
    stopifnot(nrow(coverage) == as.integer(until - from) * 24L &&
                all(file.size(paths) == files$bytes))
    if (length(paths)) {
      sample <- ncdf4::nc_open(paths[1])
      stopifnot(identical(sample$var$cmorph$units, "mm/hr"))
      ncdf4::nc_close(sample)
    }
  }
  archive <- file.path(data_dir, "raw/icon-d2-archive")
  for (inventory in list.files(file.path(archive, "sync"), "^coverage_.*[.]csv$", full.names = TRUE)) {
    coverage <- data.table::fread(inventory)
    stopifnot(file.exists(file.path(archive, "grid.nc")),
              all(coverage$parameter_files[coverage$provenance] > 0))
  }
  message("Staged data passed acquisition checks")
}
