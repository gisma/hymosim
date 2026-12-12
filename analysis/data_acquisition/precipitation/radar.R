radar_archive <- function(base, links, product, start, end) {
  stem <- paste0(product, "-(hdf5-)?([0-9]{6}|[0-9]{8})[.]tar[.]gz")
  links <- links[grepl(paste0("^", stem, "$"), links)]
  stamp <- sub(paste0("^", stem, "$"), "\\2", links)
  stamp <- ifelse(nchar(stamp) == 6L, paste0("20", stamp), stamp)
  dates <- as.Date(stamp, format = "%Y%m%d")
  use <- !is.na(dates) & dates >= start & dates < end
  links <- links[use]
  dates <- dates[use]
  # Prefer the ASCII RW archive when both versions are available for the day.
  order <- order(dates, grepl("-hdf5-", links))
  selected <- order[!duplicated(dates[order])]
  data.frame(date = dates[selected], file = links[selected],
             url = paste0(base, links[selected], recycle0 = TRUE))
}

live_radar_catalog <- function(base, links, product, days) {
  pattern <- paste0("^raa01-", tolower(product), "_10000-([0-9]{10})-dwd---bin[.]hdf5$")
  links <- links[grepl(pattern, links)]
  stamp <- sub(pattern, "\\1", links)
  date <- as.Date(paste0("20", substr(stamp, 1, 6), recycle0 = TRUE), format = "%Y%m%d")
  minute <- substr(stamp, 9, 10)
  keep <- date %in% days & if (product == "RW") minute == "50" else TRUE
  data.frame(date = date[keep], timestamp_utc = paste0("20", stamp[keep], recycle0 = TRUE),
             file = links[keep], url = paste0(base, links[keep], recycle0 = TRUE))
}

retrieve_radar <- function(data_dir, start, end) {
  stop("Weather acquisition moved to MeteoDock; HyMoSim does not download or mirror provider data.", call. = FALSE)
}
