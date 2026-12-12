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

retrieve_icon_archive <- function(data_dir, start, end, source = NULL) {
  stop("Weather acquisition moved to MeteoDock; HyMoSim does not download or mirror provider data.", call. = FALSE)
}
