cmorph_root <- "https://noaa-cdr-precip-cmorph-pds.s3.amazonaws.com/"

cmorph_catalog_page <- function(document, start, end) {
  page <- xml2::xml_ns_strip(xml2::read_xml(document))
  if (identical(xml2::xml_text(xml2::xml_find_first(page, ".//IsTruncated")), "true")) {
    stop("Incomplete CMORPH index page")
  }
  objects <- xml2::xml_find_all(page, ".//Contents")
  keys <- xml2::xml_text(xml2::xml_find_first(objects, "./Key"))
  bytes <- as.numeric(xml2::xml_text(xml2::xml_find_first(objects, "./Size")))
  pattern <- "^data/hourly/0[.]25deg/[0-9]{4}/[0-9]{2}/[0-9]{2}/CMORPH_V1[.]0_ADJ_0[.]25deg-HLY_([0-9]{10})[.]nc$"
  matches <- grepl(pattern, keys)
  stamp <- sub(pattern, "\\1", keys[matches])
  time <- as.POSIXct(strptime(stamp, "%Y%m%d%H", tz = "UTC"))
  selected <- !is.na(time) & time >= start & time < end
  keys <- keys[matches][selected]
  data.frame(interval_start = time[selected], interval_end = time[selected] + 3600,
             file = basename(keys), bytes = bytes[matches][selected],
             url = paste0(cmorph_root, keys, recycle0 = TRUE))
}

retrieve_satellite <- function(data_dir, start, end) {
  months <- seq(as.Date(format(start, "%Y-%m-01")), as.Date(format(end - 1, "%Y-%m-01")),
                by = "month")
  start_utc <- as.POSIXct(start, tz = "UTC")
  end_utc <- as.POSIXct(end, tz = "UTC")
  catalog <- do.call(rbind, lapply(format(months, "%Y/%m"), function(month) {
    prefix <- paste0("data/hourly/0.25deg/", month, "/")
    url <- paste0(cmorph_root, "?list-type=2&max-keys=1000&prefix=", curl::curl_escape(prefix))
    page <- curl::curl_fetch_memory(url, handle = curl::new_handle(
      failonerror = TRUE, connecttimeout = 15, timeout = 90
    ))
    cmorph_catalog_page(page$content, start_utc, end_utc)
  }))
  directory <- file.path(data_dir, "raw", "noaa", "cmorph_hourly")
  dir.create(directory, recursive = TRUE, showWarnings = FALSE)
  paths <- file.path(directory, format(catalog$interval_start, "%Y-%m", tz = "UTC"), catalog$file)
  message("CMORPH: ", nrow(catalog), " listed hourly files, ",
          round(sum(catalog$bytes) / 1024^2), " MiB at source")
  catalog$downloaded <- download_files(catalog$url, paths, batch_size = 96L)
  hours <- data.frame(interval_start = seq(start_utc, end_utc - 3600, by = "hour"))
  coverage <- merge(hours, catalog, by = "interval_start", all.x = TRUE)
  coverage$interval_end <- coverage$interval_start + 3600
  coverage$downloaded[is.na(coverage$downloaded)] <- FALSE
  data.table::fwrite(coverage, file.path(directory, sprintf("coverage_%s_%s.csv", start, end)))
  message("CMORPH: ", sum(coverage$downloaded), "/", nrow(coverage), " hourly files")
}
