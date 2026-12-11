read_station_map <- function(path) {
  html <- paste(readLines(path, warn = FALSE), collapse = "\n")
  pattern <- "data:application/octet-stream;base64,Zmdi[A-Za-z0-9+/=]+"
  embedded <- regmatches(html, gregexpr(pattern, html, perl = TRUE))[[1]]
  if (length(embedded) != 1L) stop("Expected one FlatGeobuf layer in the Mikrotik station map")
  payload <- sub("^data:application/octet-stream;base64,", "", embedded)
  temporary <- tempfile(fileext = ".fgb")
  on.exit(unlink(temporary))
  writeBin(jsonlite::base64_dec(payload), temporary)
  sf::st_drop_geometry(sf::st_read(temporary, quiet = TRUE))
}

read_network_inventory <- function(data_dir, network_dir) {
  raw <- file.path(data_dir, "raw", "mikrotik-burgwald")
  name <- application_settings()$network_workbook
  if (is.null(name) || !nzchar(network_dir)) stop("Explicit network directory and application workbook are required")
  workbook <- file.path(network_dir, "assets", name)
  staged <- file.path(raw, "station_inventory.xlsx")
  if (file.exists(workbook)) stage_file(workbook, staged)
  if (file.exists(staged)) {
    source <- if (file.exists(workbook)) workbook else staged
    return(list(rows = readxl::read_excel(staged), source = source))
  }
  read_public_network(data_dir)
}

read_public_network <- function(data_dir) {
  map <- file.path(data_dir, "raw", "mikrotik-burgwald", "public_station_map.html")
  public_station_map <- application_settings()$station_map_source
  if (is.null(public_station_map)) stop("No authorized station-map source configured")
  if (!all(download_files(public_station_map, map))) stop("No Mikrotik station inventory available")
  list(rows = read_station_map(map), source = public_station_map)
}
