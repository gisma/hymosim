stream_names <- function(text) {
  if (is.na(text)) return(character())
  text <- tolower(text)
  # An inventory note can refer to the receiving stream while describing another channel.
  if (grepl("paralleler|^kl trib|^\\?\\?", text)) return(character())
  names <- trimws(strsplit(sub("\\(.*", "", text), " bzw[.] ")[[1]])
  names <- sub("^(obere|untere) ", "", names)
  names <- sub("^bentref$", "bentreff", names)
  sub("^kalte wasser$", "kaltes wasser", names)
}

flow_path <- function(cell, direction, rows, columns, limit = length(direction)) {
  path <- integer(min(limit, 256L))
  row_step <- c(-1L, -1L, -1L, 0L, 1L, 1L, 1L, 0L)
  column_step <- c(1L, 0L, -1L, -1L, -1L, 0L, 1L, 1L)
  for (i in seq_len(limit)) {
    if (i > length(path)) length(path) <- min(limit, 2 * length(path))
    path[i] <- cell
    code <- direction[cell]
    if (is.na(code) || code <= 0L || code > 8L) break
    row <- (cell - 1L) %/% columns + 1L + row_step[code]
    column <- (cell - 1L) %% columns + 1L + column_step[code]
    if (row < 1L || row > rows || column < 1L || column > columns) break
    cell <- (row - 1L) * columns + column
  }
  path[seq_len(i)]
}

snap_outlet <- function(site, mapped, hydrology, direction, accumulation, radius_m) {
  size <- max(terra::res(hydrology))
  location <- sf::st_coordinates(site)[1, 1:2]
  if (is.na(terra::cellFromXY(hydrology, matrix(location, nrow = 1)))) {
    return(data.frame(cell = NA_integer_, shift_m = NA_real_, evidence = "none",
                      review = "outside_terrain"))
  }
  names <- stream_names(site$watercourse)
  separation <- as.numeric(sf::st_distance(site, mapped))
  same_name <- tolower(mapped$name) %in% names
  matched <- which(same_name & separation <= radius_m)
  close <- which(separation <= min(radius_m, 3 * size))
  if (!length(matched) && length(close)) matched <- close[which.min(separation[close])]
  evidence <- if (any(same_name[matched])) "named_watercourse" else
    if (length(matched)) "nearby_watercourse" else "terrain_only"

  search <- terra::ext(location[1] - radius_m, location[1] + radius_m,
                       location[2] - radius_m, location[2] + radius_m)
  bounds <- terra::crop(hydrology, search, snap = "out")
  xy <- terra::xyFromCell(bounds, seq_len(terra::ncell(bounds)))
  cells <- terra::cellFromXY(hydrology, xy)
  distance <- sqrt(rowSums(sweep(xy, 2, location)^2))
  area <- abs(accumulation[cells])
  valid <- which(distance <= radius_m & area > 1 & abs(direction[cells]) %in% 1:8)
  strongest_flow <- if (length(valid)) max(area[valid]) else 0
  if (length(matched)) {
    centers <- sf::st_as_sf(data.frame(x = xy[, 1], y = xy[, 2]),
                            coords = c("x", "y"), crs = sf::st_crs(site))
    reach <- sf::st_union(sf::st_geometry(mapped[matched, ]))
    offset <- as.numeric(sf::st_distance(centers, reach))
    valid <- valid[offset[valid] <= 1.5 * size]
  }
  if (!length(valid)) {
    return(data.frame(cell = NA_integer_, shift_m = NA_real_, evidence = evidence,
                      review = "no_flow_cell"))
  }

  # The nearest cell among the locally dominant flows avoids moving a point
  # farther along a reach solely because accumulation increases downstream.
  strong <- valid[area[valid] >= max(area[valid]) / 2]
  strong <- strong[order(distance[strong], -area[strong], cells[strong])]
  selected <- strong[1]
  alternatives <- strong[distance[strong] <= distance[selected] + 1.5 * size]
  window <- ceiling(4 * radius_m / min(terra::res(hydrology)))
  path <- function(cell) flow_path(cell, direction, nrow(hydrology), ncol(hydrology), window)
  downstream <- path(cells[selected])
  other_branch <- vapply(cells[alternatives], function(other) {
    !other %in% downstream && !cells[selected] %in% path(other)
  }, logical(1))
  review <- c(if (evidence != "named_watercourse") evidence,
              if (any(other_branch)) "multiple_flow_paths",
              if (strongest_flow > 10 * area[selected]) "mapped_flow_disagreement",
              if (distance[selected] > 3 * size) "long_shift",
              if (grepl("zu[s-]*-?[fl]*luss", tolower(site$watercourse))) "junction_in_inventory")
  data.frame(cell = cells[selected], shift_m = distance[selected], evidence = evidence,
             review = paste(review, collapse = "|"))
}

outer_outlets <- function(cells, direction, rows, columns) {
  routed <- which(!is.na(cells))
  downstream <- lapply(cells[routed], flow_path, direction, rows, columns)
  outer <- rep(FALSE, length(cells))
  outer[routed] <- !vapply(seq_along(routed), function(i) {
    any(cells[routed] %in% downstream[[i]][-1])
  }, logical(1))
  outer
}

assign_outlets <- function(measured, streams, hydrology, direction, accumulation, radius_m) {
  nearby <- sf::st_is_within_distance(measured, streams, dist = radius_m)
  cases <- do.call(rbind, lapply(seq_len(nrow(measured)), function(i) {
    snap_outlet(measured[i, ], streams[nearby[[i]], ], hydrology, direction, accumulation, radius_m)
  }))
  cases$outer_candidate <- outer_outlets(cases$cell, direction, nrow(hydrology), ncol(hydrology))
  cases$accumulation_cells <- abs(accumulation[cases$cell])
  cases$upstream_may_extend <- accumulation[cases$cell] < 0
  cases
}
