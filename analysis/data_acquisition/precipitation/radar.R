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
  sources <- c(RW = "/climate_environment/CDC/grids_germany/hourly/radolan/recent/asc/",
               YW = "/climate_environment/CDC/grids_germany/5_minutes/radolan/recent/")
  for (product in names(sources)) {
    base <- paste0(dwd_root, sources[[product]])
    catalog <- radar_archive(base, index_links(base), product, start, end)
    directory <- file.path(data_dir, "raw", "dwd", "radolan", tolower(product))
    dir.create(directory, recursive = TRUE, showWarnings = FALSE)
    catalog$downloaded <- download_files(catalog$url, file.path(directory, catalog$file))
    days <- data.frame(date = seq(start, end - 1, by = "day"))
    coverage <- merge(days, catalog, by = "date", all.x = TRUE)
    coverage$downloaded[is.na(coverage$downloaded)] <- FALSE
    outfile <- sprintf("coverage_%s_%s.csv", start, end)
    write.csv(coverage, file.path(directory, outfile), row.names = FALSE, na = "")
    message(product, ": ", sum(coverage$downloaded), "/", nrow(coverage), " daily archives")

    recent_gap <- coverage$date[!coverage$downloaded & coverage$date >= Sys.Date() - 2]
    if (length(recent_gap)) {
      live_base <- paste0(dwd_root, "/weather/radar/radolan/", tolower(product), "/")
      live <- live_radar_catalog(live_base, index_links(live_base), product, recent_gap)
      live$downloaded <- download_files(live$url, file.path(directory, "live", live$file))
      write.csv(live, file.path(directory, paste0("live_", outfile)), row.names = FALSE, na = "")
      message(product, ": ", sum(live$downloaded), " live files for recent archive gaps")
    }
  }
}
