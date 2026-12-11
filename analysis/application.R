# Explicit regional choices; no collector or provider-archive configuration.
application_settings <- function(required = TRUE) {
  path <- Sys.getenv("HYMOSIM_APPLICATION")
  if (!nzchar(path)) {
    if (required) stop("Select an application definition with HYMOSIM_APPLICATION")
    return(list())
  }
  value <- jsonlite::fromJSON(path, simplifyVector = TRUE)
  if (!identical(value$schema_version, 1L)) stop("Unsupported application definition")
  value
}
