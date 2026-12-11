atk_watercourse_items <- paste0(
  "https://inspire-hessen.de/ows/datasets/org.2.92851c1f-c896-4fbc-8762-314fd84e4165_ogcapi",
  "/collections/WatercourseLink/items"
)
osm_watercourse_endpoint <- "https://maps.mail.ru/osm/tools/overpass/api/interpreter"

watercourse_bbox <- function(bbox) {
  unname(bbox[c("xmin", "ymin", "xmax", "ymax")])
}

atk_watercourse_name <- function(properties) {
  names <- lapply(properties$geographicalName, function(value) value$GeographicalName)
  official <- vapply(names, function(value) {
    status <- value$nameStatus$href
    length(status) == 1L && endsWith(status, "/official")
  }, logical(1))
  ordered <- c(names[official], names[!official])
  values <- lapply(ordered, function(value) value$spelling$SpellingOfName$text)
  values <- unlist(values, use.names = FALSE)
  if (length(values)) values[1] else NA_character_
}

coordinates_matrix <- function(points) {
  do.call(rbind, lapply(points, unlist, use.names = FALSE))
}

read_atkis_watercourses <- function(raw, bbox) {
  query <- paste(watercourse_bbox(bbox), collapse = ",")
  url <- paste0(atk_watercourse_items, "?f=json&limit=500&bbox=", curl::curl_escape(query))
  sources <- list()
  records <- list()
  expected <- NULL
  while (length(url)) {
    if (!all(startsWith(url, paste0(atk_watercourse_items, "?"))) ||
        url %in% vapply(sources, function(row) row$url, character(1))) {
      stop("Unexpected ATKIS page link")
    }
    path <- file.path(raw, sprintf("atkis_%03d.geojson", length(sources) + 1L))
    if (!all(download_files(url, path))) stop("Could not retrieve ATKIS watercourses")
    page <- jsonlite::fromJSON(path, simplifyVector = FALSE)
    if (!identical(page$type, "FeatureCollection") ||
        length(page$features) != page$numberReturned || is.null(page$numberMatched)) {
      stop("Unexpected ATKIS response")
    }
    if (is.null(expected)) expected <- page$numberMatched
    if (expected != page$numberMatched) stop("ATKIS feature count changed during retrieval")
    records <- c(records, page$features)
    sources[[length(sources) + 1L]] <- data.frame(provider = "ATKIS", file = basename(path), url = url,
      source_timestamp_utc = page$timeStamp, features = page$numberReturned)
    links <- Filter(function(link) identical(link$rel, "next"), page$links)
    url <- vapply(links, function(link) link$href, character(1))
    if (length(url) > 1L) stop("ATKIS returned multiple next-page links")
  }
  ids <- vapply(records, function(row) row$id, character(1))
  if (length(ids) != expected || !length(ids) || anyDuplicated(ids)) stop("Incomplete ATKIS watercourse layer")
  geometry <- lapply(records, function(row) {
    shape <- row$geometry
    if (identical(shape$type, "LineString")) return(sf::st_linestring(coordinates_matrix(shape$coordinates)))
    if (identical(shape$type, "MultiLineString")) {
      return(sf::st_multilinestring(lapply(shape$coordinates, coordinates_matrix)))
    }
    stop("Unexpected ATKIS watercourse geometry: ", shape$type)
  })
  layer <- sf::st_sf(source_id = ids,
    name = vapply(records, function(row) atk_watercourse_name(row$properties), character(1)),
    fictitious = vapply(records, function(row) isTRUE(row$properties$fictitious), logical(1)),
    geometry = sf::st_sfc(geometry, crs = 4326))
  list(layer = layer, sources = do.call(rbind, sources))
}

read_osm_watercourses <- function(raw, bbox) {
  bounds <- paste(watercourse_bbox(bbox)[c(2, 1, 4, 3)], collapse = ",")
  query <- paste0('[out:json][timeout:90];way["waterway"~"^(river|stream|canal|drain|ditch)$"](',
                  bounds, ");out geom;")
  url <- paste0(osm_watercourse_endpoint, "?data=", curl::curl_escape(query))
  path <- file.path(raw, "osm_overpass.json")
  if (!all(download_files(url, path))) stop("Could not retrieve OSM watercourses")
  response <- jsonlite::fromJSON(path, simplifyVector = FALSE)
  ways <- response$elements
  if (!length(ways) || length(response$remark)) stop("Incomplete Overpass response")
  ids <- vapply(ways, function(way) format(way$id, scientific = FALSE, trim = TRUE), character(1))
  if (anyDuplicated(ids)) stop("Duplicate Overpass ways")
  tag <- function(way, key) if (is.null(way$tags[[key]])) NA_character_ else way$tags[[key]]
  geometry <- lapply(ways, function(way) {
    if (!identical(way$type, "way") || length(way$geometry) < 2L) stop("Incomplete OSM way geometry")
    sf::st_linestring(do.call(rbind, lapply(way$geometry, function(point) c(point$lon, point$lat))))
  })
  layer <- sf::st_sf(source_id = ids, name = vapply(ways, tag, character(1), "name"),
                    waterway = vapply(ways, tag, character(1), "waterway"),
                    geometry = sf::st_sfc(geometry, crs = 4326))
  list(layer = layer, sources = data.frame(provider = "OpenStreetMap", file = basename(path), url = url,
    source_timestamp_utc = response$osm3s$timestamp_osm_base, features = length(ways)))
}

retrieve_watercourses <- function(data_dir, bbox) {
  extent <- paste(watercourse_bbox(bbox), collapse = "_")
  raw <- file.path(data_dir, "raw", "watercourses", extent)
  target <- file.path(data_dir, "static", "watercourses")
  files <- c(ATKIS = "atkis_waterways.gpkg", OpenStreetMap = "osm_waterways.gpkg")
  if (dir.exists(target)) {
    marker <- file.path(target, "extent.txt")
    if (file.exists(marker) && identical(readLines(marker), extent) &&
        all(file.exists(file.path(target, c(files, "sources.csv"))))) {
      message("The primary-source watercourse package already covers the requested extent")
      return(invisible(target))
    }
    stop("A watercourse package already exists with a different extent or provenance")
  }
  dir.create(dirname(target), recursive = TRUE, showWarnings = FALSE)
  stage <- tempfile(pattern = "watercourses-", tmpdir = dirname(target))
  dir.create(stage)
  on.exit(unlink(stage, recursive = TRUE), add = TRUE)
  package <- list(ATKIS = read_atkis_watercourses(raw, bbox), OpenStreetMap = read_osm_watercourses(raw, bbox))
  for (provider in names(package)) {
    sf::st_write(package[[provider]]$layer, file.path(stage, files[[provider]]), "lines", quiet = TRUE)
    message(provider, ": ", nrow(package[[provider]]$layer), " watercourse features")
  }
  sources <- do.call(rbind, lapply(package, function(value) value$sources))
  sources$file <- file.path("raw", "watercourses", extent, sources$file)
  write.csv(sources, file.path(stage, "sources.csv"), row.names = FALSE)
  writeLines(extent, file.path(stage, "extent.txt"))
  if (!file.rename(stage, target)) stop("Could not publish the watercourse package")
  invisible(target)
}
