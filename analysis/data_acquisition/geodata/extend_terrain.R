terrain_tile_catalog <- function(extent, padding_m, tile_m = 5000L, resolution_m = 10L,
                                 product = c("dgm1", "dom1")) {
  product <- match.arg(product)
  x <- seq(floor((extent[1] - padding_m) / tile_m) * tile_m,
           ceiling((extent[2] + padding_m) / tile_m) * tile_m - tile_m, by = tile_m)
  y <- seq(floor((extent[3] - padding_m) / tile_m) * tile_m,
           ceiling((extent[4] + padding_m) / tile_m) * tile_m - tile_m, by = tile_m)
  tiles <- expand.grid(easting = x, northing = y)
  coverage <- c(dgm1 = "he_dgm1", dom1 = "dom1")[[product]]
  base <- paste0("https://inspire-hessen.de/raster/", product, "/ows",
                 "?SERVICE=WCS&REQUEST=GetCoverage&VERSION=2.0.1&COVERAGEID=", coverage, "&FORMAT=GTIFF")
  pixels <- tile_m / resolution_m
  east <- curl::curl_escape(sprintf("E(%d,%d)", tiles$easting, tiles$easting + tile_m))
  north <- curl::curl_escape(sprintf("N(%d,%d)", tiles$northing, tiles$northing + tile_m))
  scale <- curl::curl_escape(sprintf("E(%d),N(%d)", pixels, pixels))
  tiles$url <- paste0(base, "&SUBSET=", east, "&SUBSET=", north, "&SCALESIZE=", scale)
  tiles$file <- sprintf("%s_wcs_%dm_%d_%d.tif", product, resolution_m, tiles$easting, tiles$northing)
  tiles
}

fetch_terrain_tiles <- function(extent, data_dir, padding_m, tile_m, resolution_m, product) {
  tiles <- terrain_tile_catalog(extent, padding_m, tile_m, resolution_m, product)
  directory <- file.path(data_dir, "raw", "hvbg", sprintf("%s_wcs_%dm", product, resolution_m))
  paths <- file.path(directory, tiles$file)
  available <- download_files(tiles$url, paths, batch_size = 4L)
  if (!all(available)) available <- download_files(tiles$url, paths, batch_size = 1L)  # one retry, one at a time
  if (!all(available)) {
    stop("Terrain tiles unavailable after retry (", sum(!available), " of ", length(paths), "): ",
         paste(basename(paths[!available]), collapse = ", "),
         ". Rerun to continue; cached tiles are kept. Error details: warnings()")
  }

  for (i in seq_len(nrow(tiles))) {
    tile <- terra::rast(paths[i])
    x <- tiles$easting[i]
    y <- tiles$northing[i]
    if (!terra::same.crs(tile, "EPSG:25832") || !all(terra::res(tile) == resolution_m) ||
        !all(as.vector(terra::ext(tile)) == c(x, x + tile_m, y, y + tile_m))) {
      stop("Unexpected terrain tile grid: ", paths[i])
    }
  }
  tiles$cached_at_utc <- format(file.mtime(paths), "%Y-%m-%dT%H:%M:%SZ", tz = "UTC")
  list(tiles = tiles, paths = paths, directory = directory)
}

extend_terrain <- function(terrain, data_dir, padding_m = 5000L) {
  extent <- as.vector(terra::ext(terra::rast(terrain)))
  inputs <- fetch_terrain_tiles(extent, data_dir, padding_m, 5000L, 10L, "dgm1")
  tiles <- inputs$tiles
  key <- sprintf("%d_%d_%d_%d", min(tiles$easting), min(tiles$northing),
                 max(tiles$easting) + 5000, max(tiles$northing) + 5000)
  mosaic <- file.path(inputs$directory, paste0("terrain_", key, ".vrt"))
  terra::vrt(inputs$paths, filename = mosaic, overwrite = TRUE)
  write.csv(tiles, file.path(inputs$directory, paste0("sources_", key, ".csv")), row.names = FALSE)
  message(nrow(tiles), " official terrain tiles available for ", key)
  mosaic
}
