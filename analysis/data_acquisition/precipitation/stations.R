station_metadata <- function(path, bbox, start, end) {
  metadata <- utils::read.fwf(
    path, widths = c(6, 9, 9, 15, 12, 10, 41, 41, 4), skip = 2,
    col.names = c("id", "active_from", "active_to", "elevation_m",
                  "latitude", "longitude", "station", "state", "operator"),
    strip.white = TRUE, fileEncoding = "Latin1", comment.char = ""
  )
  metadata <- subset(metadata, is.finite(longitude) & is.finite(latitude))
  metadata$active_from <- as.Date(as.character(metadata$active_from), format = "%Y%m%d")
  metadata$active_to <- as.Date(as.character(metadata$active_to), format = "%Y%m%d")
  metadata <- subset(metadata, !is.na(id) & active_from < end & active_to >= start)
  metadata$station_id <- sprintf("%05d", metadata$id)
  points <- sf::st_as_sf(metadata, coords = c("longitude", "latitude"), crs = 4326, remove = FALSE)
  area <- sf::st_as_sfc(sf::st_bbox(bbox, crs = sf::st_crs(4326)))
  search_area <- sf::st_buffer(sf::st_transform(area, 25832), 50000)
  inside <- lengths(sf::st_intersects(sf::st_transform(points, 25832), search_area)) > 0L
  sf::st_drop_geometry(points[inside, setdiff(names(points), "id")])
}

station_archives <- function(base, links, ids, start, end, type) {
  pattern <- switch(type,
    historical = "^5minutenwerte_nieder_([0-9]{5})_([0-9]{8})_([0-9]{8})_hist[.]zip$",
    recent = "^5minutenwerte_nieder_([0-9]{5})_akt[.]zip$",
    now = "^5minutenwerte_nieder_([0-9]{5})_now[.]zip$"
  )
  files <- links[grepl(pattern, links)]
  stations <- sub(pattern, "\\1", files)
  selected <- stations %in% ids
  if (type == "historical") {
    begins <- as.Date(sub(pattern, "\\2", files), format = "%Y%m%d")
    ends <- as.Date(sub(pattern, "\\3", files), format = "%Y%m%d")
    selected <- selected & begins < end & ends >= start
  }
  data.frame(file = files[selected], station_id = stations[selected],
             type = rep(type, sum(selected)),
             url = paste0(base, files[selected], recycle0 = TRUE))
}

read_station_archive <- function(path, start, end) {
  members <- utils::unzip(path, list = TRUE)$Name
  product <- members[grepl("^produkt_.*[.]txt$", basename(members))]
  if (length(product) != 1L) stop("Expected one product table in ", basename(path))
  temporary <- tempfile()
  dir.create(temporary)
  on.exit(unlink(temporary, recursive = TRUE))
  table <- utils::unzip(path, files = product, exdir = temporary, junkpaths = TRUE)
  rows <- data.table::fread(table, sep = ";", strip.white = TRUE,
                            select = c("STATIONS_ID", "MESS_DATUM", "RS_05", "QN_5min"))
  interval_end <- as.POSIXct(strptime(as.character(rows$MESS_DATUM), "%Y%m%d%H%M", tz = "UTC"))
  interval_start <- interval_end - 300
  keep <- !is.na(interval_end) & interval_start >= start & interval_end <= end
  values <- rows$RS_05[keep]
  values[values < 0] <- NA_real_
  data.table::data.table(station_id = sprintf("%05d", rows$STATIONS_ID[keep]),
                         interval_start = interval_start[keep], interval_end = interval_end[keep],
                         precipitation_mm = values, quality_flag = rows$QN_5min[keep])
}

merge_station_rows <- function(rows) {
  rows[, missing := is.na(precipitation_mm)]
  rows[, priority := match(type, c("historical", "recent", "now"))]
  data.table::setorder(rows, station_id, interval_end, missing, priority)
  rows <- unique(rows, by = c("station_id", "interval_end"))
  rows[, c("missing", "priority") := NULL]
  rows
}

retrieve_stations <- function(data_dir, bbox, start, end) {
  stop("Weather acquisition moved to MeteoDock; HyMoSim does not download or mirror provider data.", call. = FALSE)
}
