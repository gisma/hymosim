land_use_query <- function(bbox, ...) {
  endpoint <- "https://www.gds.hessen.de/wfs2/aaa-suite/cgi-bin/alkis/vereinf/wfs"
  crs <- "urn:ogc:def:crs:EPSG::25832"
  area <- sf::st_as_sfc(sf::st_bbox(bbox, crs = sf::st_crs(4326)))
  envelope <- sf::st_bbox(sf::st_transform(area, 25832))
  coordinates <- c(floor(envelope[1:2]), ceiling(envelope[3:4]))
  parameters <- c(list(service = "WFS", version = "2.0.0", request = "GetFeature",
                       typeNames = "ave:Nutzung", srsName = crs,
                       bbox = paste(c(format(coordinates, scientific = FALSE, trim = TRUE), crs),
                                    collapse = ",")), list(...))
  form <- paste0(names(parameters), "=", curl::curl_escape(as.character(parameters)), collapse = "&")
  paste0(endpoint, "?", form)
}

retrieve_land_use <- function(data_dir, bbox) {
  raw <- file.path(data_dir, "raw", "hvbg", "alkis")
  output <- file.path(data_dir, "static", "land_use")
  dir.create(output, recursive = TRUE, showWarnings = FALSE)
  count_url <- land_use_query(bbox, resultType = "hits")
  response <- curl::curl_fetch_memory(count_url, handle = curl::new_handle(
    failonerror = TRUE, connecttimeout = 15, timeout = 90
  ))
  metadata <- xml2::read_xml(response$content)
  count <- as.integer(xml2::xml_attr(xml2::xml_root(metadata), "numberMatched"))
  if (is.na(count) || count < 1L) stop("No ALKIS land-use features in the acquisition area")
  offsets <- seq(0L, count - 1L, by = 2000L)
  urls <- vapply(offsets, function(offset) {
    land_use_query(bbox, startIndex = offset, count = 2000L, sortBy = "oid")
  }, character(1))
  paths <- file.path(raw, sprintf("land_use_%05d.gml", offsets))
  if (!all(download_files(urls, paths))) stop("Incomplete ALKIS download")
  fields <- c("gml_id", "oid", "aktualit", "nutzart", "bez", "name")
  pages <- lapply(paths, function(path) {
    page <- sf::st_read(path, quiet = TRUE, int64_as_string = TRUE)
    if (!"gml_id" %in% names(page)) stop("Missing ALKIS feature identifiers in ", basename(path))
    for (field in setdiff(fields, names(page))) page[[field]] <- NA_character_
    page[, fields]
  })
  land_use <- do.call(rbind, pages)
  if (nrow(land_use) != count || anyDuplicated(land_use$gml_id)) {
    stop("Incomplete ALKIS layer (", nrow(land_use), " of ", count, " features)")
  }
  sf::st_write(land_use, file.path(output, "alkis_land_use.gpkg"), layer = "alkis_land_use",
               delete_layer = TRUE, quiet = TRUE)
  write.csv(data.frame(file = basename(paths), url = urls),
            file.path(output, "alkis_land_use_sources.csv"), row.names = FALSE)
  message("ALKIS actual land use: ", nrow(land_use), " features")
}
