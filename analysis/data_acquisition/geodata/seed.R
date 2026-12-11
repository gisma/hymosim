stage_file <- function(source, destination) {
  if (!file.exists(source)) stop("Missing input: ", source)
  dir.create(dirname(destination), recursive = TRUE, showWarnings = FALSE)
  if (file.exists(destination)) return(invisible(destination))
  temporary <- tempfile(tmpdir = dirname(destination))
  on.exit(unlink(temporary))
  if (!file.copy(source, temporary) || !file.rename(temporary, destination)) {
    stop("Could not stage ", destination)
  }
  invisible(destination)
}

seed_geodata <- function(data_dir, course_dir, network_dir, bbox, repository) {
  out <- file.path(data_dir, "static")
  sources <- unlist(application_settings()$static_source_map, use.names = TRUE)
  if (!length(sources) || !nzchar(course_dir)) stop("Explicit static source mapping and course directory are required")
  for (name in names(sources)) {
    stage_file(file.path(course_dir, sources[[name]]), file.path(out, name))
  }

  write_registry_extent(data_dir, repository, bbox)
  write.csv(data.frame(
    output = c(names(sources), "acquisition_extent.gpkg"),
    input = c(unname(file.path(course_dir, sources)), "station registry model_sites projection")
  ), file.path(out, "sources.csv"), row.names = FALSE)
}

bb_union <- function(first, second) {
  c(xmin = min(first[["xmin"]], second[["xmin"]]),
    ymin = min(first[["ymin"]], second[["ymin"]]),
    xmax = max(first[["xmax"]], second[["xmax"]]),
    ymax = max(first[["ymax"]], second[["ymax"]]))
}
