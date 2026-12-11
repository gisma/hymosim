# Tributary domains: one hydraulic domain per Burgwald tributary, down to its mouth into the
# first larger receiving stream. The receiving stream itself is not part of the domain.
# Measurement sites upstream on the tributary become internal gauges of that domain.
#
# The mouth is found on the terrain: from each downstream-most site the D8 flow path is followed
# downstream; the mouth is the last cell before the first junction at which a branch larger than
# the tributary joins AND that junction lies within 50 m of the mapped receiving river of the
# group (Wohra, Wetschaft, Rotes Wasser, Eder). Confluences of Burgwald brooks before it are
# passed. Without a mapped match, the first junction with a branch more than twice the
# tributary's area is used and flagged. Sites whose paths share a mouth form one
# domain; a site lying on the receiving river of its group keeps its own candidate catchment.

tributary_mouths <- function(cases, sites, streams, hydrology, direction, accumulation, check_m = 50) {
  rows <- nrow(hydrology)
  columns <- ncol(hydrology)
  outer <- which(cases$outer_candidate & !is.na(cases$cell))
  do.call(rbind, lapply(outer, function(i) {
    group <- sites$drainage_group[i]
    base <- data.frame(station_id = sites$station_id[i], drainage_group = group,
                       mouth_cell = NA_integer_, distance_m = NA_real_, tributary_cells = NA_real_,
                       joining_cells = NA_real_, mapped_at_mouth = "", mapped_distance_m = NA_real_, review = "")
    if (tolower(group) %in% stream_names(sites$watercourse[i])) {
      base$review <- "on_receiving_river"
      return(base)
    }
    path <- flow_path(cases$cell[i], direction, rows, columns)
    signed <- accumulation[path]
    area <- abs(signed)
    joining <- diff(area) - 1                      # cells entering between consecutive path cells
    jump <- which(joining > area[-length(area)])   # a larger branch joins
    if (!length(jump)) {
      base$review <- "no_larger_stream_in_terrain"
      return(base)
    }
    # Confluences of Burgwald brooks are passed: the mouth is the first junction with a larger
    # branch that lies at the mapped receiving river of the group (decided 30 Nov 2026). Without a
    # mapped match, the first junction with a branch more than twice the tributary is taken.
    receiver <- streams[tolower(streams$name) %in% tolower(group), ]
    at_receiver <- if (nrow(receiver)) {
      junction <- terra::xyFromCell(hydrology, path[jump + 1L])
      points <- sf::st_as_sf(data.frame(x = junction[, 1], y = junction[, 2]), coords = c("x", "y"), crs = 25832)
      lengths(sf::st_is_within_distance(points, sf::st_union(sf::st_geometry(receiver)), dist = check_m)) > 0
    } else rep(FALSE, length(jump))
    if (any(at_receiver)) {
      mouth <- jump[which(at_receiver)[1]]
    } else {
      large <- jump[joining[jump] > 2 * area[jump]]
      if (!length(large)) {
        base$review <- "receiving_river_not_found"
        return(base)
      }
      mouth <- large[1]
      base$review <- "mouth_without_mapped_receiver"
    }
    # negative accumulation = contributing area may extend beyond the terrain; only up to the mouth matters
    if (any(signed[seq_len(mouth + 1)] < 0, na.rm = TRUE)) {
      base$review <- paste(c(if (nzchar(base$review)) base$review, "accumulation_open_at_edge"), collapse = "|")
    }
    xy <- terra::xyFromCell(hydrology, path[seq_len(mouth)])
    base$mouth_cell <- path[mouth]
    base$distance_m <- if (mouth > 1) sum(sqrt(rowSums(diff(xy)^2))) else 0
    base$tributary_cells <- area[mouth]
    base$joining_cells <- joining[mouth]
    point <- sf::st_as_sf(data.frame(x = xy[mouth, 1], y = xy[mouth, 2]), coords = c("x", "y"), crs = 25832)
    nearest <- sf::st_nearest_feature(point, streams)
    separation <- as.numeric(sf::st_distance(point, streams[nearest, ]))
    base$mapped_at_mouth <- if (separation <= check_m) as.character(streams$name[nearest]) else ""
    base$mapped_distance_m <- separation
    base
  }))
}

tributary_catchments <- function(mouths, sites_on_grid, hydrology, export, contact, hydraulic_extent) {
  resolution <- prod(terra::res(hydrology))
  found <- mouths[!is.na(mouths$mouth_cell), ]
  if (!nrow(found)) return(NULL)
  do.call(rbind, lapply(split(found, found$mouth_cell), function(m) {
    cell <- m$mouth_cell[1]
    xy <- terra::xyFromCell(hydrology, cell)
    name <- paste0("tributary_", cell)
    grass("r.water.outlet", "input=direction", paste0("output=", name),
          paste0("coordinates=", paste(format(xy, scientific = FALSE, trim = TRUE), collapse = ",")))
    mask <- export(name, "Byte") == 1
    count <- terra::global(mask, "sum", na.rm = TRUE)[1, 1]
    touches <- terra::global(mask & contact, "sum", na.rm = TRUE)[1, 1] > 0
    polygon <- sf::st_as_sf(terra::as.polygons(terra::ifel(mask, 1, NA), values = FALSE))
    box <- sf::st_bbox(polygon)
    inside_hydraulic <- box["xmin"] >= hydraulic_extent[1] && box["xmax"] <= hydraulic_extent[2] &&
      box["ymin"] >= hydraulic_extent[3] && box["ymax"] <= hydraulic_extent[4]
    site_cells <- terra::cellFromXY(hydrology, sf::st_coordinates(sites_on_grid)[, 1:2, drop = FALSE])
    inner <- sites_on_grid$station_id[terra::values(mask, mat = FALSE)[site_cells] %in% TRUE]
    review <- c(m$review[nzchar(m$review)], if (touches) "touches_terrain_edge",
                if (!inside_hydraulic) "beyond_hydraulic_terrain")
    sf::st_sf(drainage_group = m$drainage_group[1], mouth_cell = cell, x = xy[1], y = xy[2],
              outer_sites = paste(m$station_id, collapse = ","),
              mouth_distance_m = max(m$distance_m),
              basin_cells = count, area_km2 = count * resolution / 1e6,
              inner_sites = paste(sort(unique(inner)), collapse = ","),
              touches_terrain_edge = touches, beyond_hydraulic_terrain = !inside_hydraulic,
              review = paste(unique(review), collapse = "|"), geometry = sf::st_geometry(polygon))
  }))
}
