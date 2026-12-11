# Legacy mirror of the separate MeteoDock archive (independent repository on another
# machine) into raw/icon-d2-archive. Only grid.nc and the days of the
# requested window are copied; the files are not changed.

icon_archive_filters <- function(start, end) {
  days <- seq(start, end - 1, by = "day")
  c("--include=/grid.nc", "--include=/data/",
    unique(sprintf("--include=/data/%s/", format(days, "%Y"))),
    unique(sprintf("--include=/data/%s/", format(days, "%Y/%m"))),
    sprintf("--include=/data/%s/***", format(days, "%Y/%m/%Y-%m-%d")),
    "--include=/provenance/",
    sprintf("--include=/provenance/%s.jsonl", format(days)),
    "--exclude=*")
}

icon_archive_coverage <- function(target, start, end) {
  days <- seq(start, end - 1, by = "day")
  data.frame(
    day = format(days),
    provenance = file.exists(file.path(target, "provenance", sprintf("%s.jsonl", format(days)))),
    parameter_files = vapply(days, function(day) {
      length(list.files(file.path(target, "data", format(day, "%Y/%m/%Y-%m-%d")), "[.]nc$"))
    }, integer(1))
  )
}

retrieve_icon_archive <- function(data_dir, start, end,
                                  source = Sys.getenv("BURGWALDHYDRO_ICON_ARCHIVE")) {
  if (!nzchar(source)) {
    stop("Set BURGWALDHYDRO_ICON_ARCHIVE to the archive root (host:/path or a local path).")
  }
  if (!nzchar(Sys.which("rsync"))) stop("rsync is not installed")
  target <- file.path(data_dir, "raw", "icon-d2-archive")
  dir.create(file.path(target, "sync"), recursive = TRUE, showWarnings = FALSE)
  started <- format(Sys.time(), "%Y-%m-%dT%H:%M:%SZ", tz = "UTC")
  output <- suppressWarnings(system2(
    "rsync",
    shQuote(c("-a", "--itemize-changes", icon_archive_filters(start, end),
              paste0(sub("/+$", "", source), "/"), paste0(target, "/"))),
    stdout = TRUE, stderr = TRUE))
  status <- attr(output, "status")
  if (is.null(status)) status <- 0L
  finished <- format(Sys.time(), "%Y-%m-%dT%H:%M:%SZ", tz = "UTC")
  stamp <- gsub("[-:]", "", finished)
  writeLines(output, file.path(target, "sync", sprintf("rsync_%s.log", stamp)))
  record <- data.frame(source = source, window_start = format(start), window_end = format(end),
                       started_utc = started, finished_utc = finished, rsync_status = status,
                       files_changed = sum(startsWith(output, ">f")),
                       rsync_version = sub("^rsync +version +([^ ]+).*", "\\1",
                                           system2("rsync", "--version", stdout = TRUE)[1]))
  log <- file.path(target, "sync", "sync_log.csv")
  write.table(record, log, sep = ",", row.names = FALSE, append = file.exists(log),
              col.names = !file.exists(log))
  if (status != 0L) stop("rsync failed with status ", status, ", see ", log)
  if (!file.exists(file.path(target, "grid.nc"))) stop("grid.nc missing in ", source)
  write.csv(icon_archive_coverage(target, start, end),
            file.path(target, "sync", sprintf("coverage_%s_%s.csv", start, end)), row.names = FALSE)
  invisible(record)
}
