bfd50_service <- "https://umweltdaten.hessen.de/arcgis/rest/services/boden/bfd50/MapServer"
# BFD5L: soil data 1:5000 for agricultural land from the official soil survey (Bodenschaetzung).
# Layer 1 (BFD5L_M46) carries the texture group BODENART (S, Sl, lS, SL, sL, L, LT, T, Mo ...).
# Forest is not surveyed by the Bodenschaetzung, so this layer leaves forest areas uncovered.
bfd5l_service <- "https://geodienste-umwelt.hessen.de/arcgis/rest/services/boden/bfd5l/MapServer"

soil_query <- function(layer, bbox, ..., base = bfd50_service) {
  parameters <- c(list(where = "1=1", geometry = paste(bbox, collapse = ","),
                       geometryType = "esriGeometryEnvelope", inSR = "4326"), list(...))
  query <- paste0(names(parameters), "=", curl::curl_escape(as.character(parameters)), collapse = "&")
  paste0(base, "/", layer, "/query?", query)
}

retrieve_soils <- function(data_dir, bbox) {
  layers <- list(soil_groups = list(1, bfd50_service, "bfd50"),
                 field_capacity_1m = list(2, bfd50_service, "bfd50"),
                 available_field_capacity_1m = list(3, bfd50_service, "bfd50"),
                 soil_texture_agricultural = list(1, bfd5l_service, "bfd5l"))
  out <- file.path(data_dir, "static", "soils")
  dir.create(out, recursive = TRUE, showWarnings = FALSE)
  for (name in names(layers)) {
    layer <- layers[[name]][[1]]
    base <- layers[[name]][[2]]
    raw <- file.path(data_dir, "raw", "hlnug", layers[[name]][[3]])
    count_url <- soil_query(layer, bbox, returnCountOnly = "true", f = "json", base = base)
    response <- curl::curl_fetch_memory(count_url, handle = curl::new_handle(
      failonerror = TRUE, connecttimeout = 15, timeout = 90
    ))
    count <- jsonlite::fromJSON(rawToChar(response$content))$count
    if (length(count) != 1L || !is.finite(count) || count < 1L) stop("No HLNUG soil features for ", name)
    offsets <- seq(0L, count - 1L, by = 1000L)
    urls <- vapply(offsets, function(offset) {
      soil_query(layer, bbox, outFields = "*", outSR = "4326", resultOffset = offset,
                 resultRecordCount = 1000, orderByFields = "OBJECTID", f = "geojson", base = base)
    }, character(1))
    paths <- file.path(raw, sprintf("%s_%05d.geojson", name, offsets))
    if (!all(download_files(urls, paths, rep(TRUE, length(paths))))) stop("Incomplete HLNUG soil download: ", name)
    features <- do.call(rbind, lapply(paths, sf::st_read, quiet = TRUE))
    if (nrow(features) != count || anyDuplicated(features$OBJECTID)) {
      stop("Incomplete HLNUG soil layer: ", name, " (", nrow(features), " of ", count, " features)")
    }
    sf::st_write(features, file.path(out, paste0(name, ".gpkg")), layer = name,
                 delete_layer = TRUE, quiet = TRUE)
    write.csv(data.frame(file = basename(paths), url = urls), file.path(out, paste0(name, "_sources.csv")),
              row.names = FALSE)
    message("HLNUG soils ", name, ": ", nrow(features), " features")
  }
}
