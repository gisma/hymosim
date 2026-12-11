# Acquire the native HVBG terrain and surface grids as a single source package.

retrieve_elevation <- function(data_dir, bbox, tile_m = 2000L) {
  area <- sf::st_bbox(bbox, crs = sf::st_crs(4326))
  extent <- sf::st_transform(area, sf::st_crs(25832))
  bounds <- unname(as.numeric(extent[c("xmin", "xmax", "ymin", "ymax")]))
  if (any(!is.finite(bounds)) || bounds[1] >= bounds[2] || bounds[3] >= bounds[4]) {
    stop("A valid acquisition extent is required")
  }

  target <- file.path(data_dir, "static", "terrain")
  if (dir.exists(target)) {
    manifest <- file.path(target, "hvbg_extent.csv")
    files <- c("dgm_1m.tif", "dom_1m.tif", "dgm1_sources.csv", "dom1_sources.csv")
    if (file.exists(manifest) && all(file.exists(file.path(target, files))) &&
        isTRUE(all.equal(read.csv(manifest)$coordinate, bounds))) {
      message("The primary-source elevation package already covers the requested extent")
      return(invisible(target))
    }
    stop("An elevation package already exists with different or incomplete provenance. Use a new data directory.")
  }
  dir.create(dirname(target), recursive = TRUE, showWarnings = FALSE)
  stage <- tempfile(pattern = "terrain-", tmpdir = dirname(target))
  dir.create(stage)
  on.exit(unlink(stage, recursive = TRUE), add = TRUE)

  for (product in c("dgm1", "dom1")) {
    inputs <- fetch_terrain_tiles(bounds, data_dir, 0L, tile_m, 1L, product)
    mosaic <- terra::vrt(inputs$paths)
    raster <- terra::crop(mosaic, terra::ext(bounds), snap = "out")
    filename <- paste0(sub("1$", "", product), "_1m.tif")
    terra::writeRaster(raster, file.path(stage, filename), datatype = "FLT4S",
                       gdal = c("COMPRESS=DEFLATE", "TILED=YES", "BIGTIFF=IF_SAFER"))
    write.csv(inputs$tiles, file.path(stage, paste0(product, "_sources.csv")), row.names = FALSE)
  }
  terrain <- terra::rast(file.path(stage, "dgm_1m.tif"))
  surface <- terra::rast(file.path(stage, "dom_1m.tif"))
  if (!terra::compareGeom(terrain, surface, stopOnError = FALSE)) {
    stop("HVBG DGM1 and DOM1 do not share the same grid")
  }
  write.csv(data.frame(axis = c("xmin", "xmax", "ymin", "ymax"), coordinate = bounds),
            file.path(stage, "hvbg_extent.csv"), row.names = FALSE)
  if (!file.rename(stage, target)) stop("Could not publish the elevation package")
  message("Published primary-source DGM1 and DOM1 in ", target)
  invisible(target)
}
