# ICON-D2 from the Open-Meteo Historical Forecast archive (chained short leads,
# available from 2022-11-24). One request per month for all points; the raw JSON
# responses are kept unchanged (gzip). Points are the centres of the native
# ICON-D2 cells whose triangles intersect the acquisition envelope, taken from
# the mirrored archive grid (raw/icon-d2-archive/grid.nc, after grid-vertices).
# Licence: CC BY 4.0, attribution Open-Meteo.com and Deutscher Wetterdienst.

open_meteo_endpoint <- "https://historical-forecast-api.open-meteo.com/v1/forecast"
open_meteo_first_day <- as.Date("2022-11-24")

# Variable names to be confirmed by the first test request (an unknown name is
# rejected by the API with HTTP 400). derived = computed by Open-Meteo, not an
# ICON output field (Open-Meteo DWD API documentation, read 1 Dec 2026).
open_meteo_variables <- data.frame(
  name = c("temperature_2m", "relative_humidity_2m", "dew_point_2m",
           "precipitation", "rain", "showers", "snowfall",
           "direct_radiation", "diffuse_radiation", "shortwave_radiation",
           "surface_pressure", "pressure_msl",
           "wind_speed_10m", "wind_direction_10m", "wind_gusts_10m", "cloud_cover",
           "et0_fao_evapotranspiration",
           "soil_moisture_0_to_1cm", "soil_moisture_1_to_3cm", "soil_moisture_3_to_9cm",
           "soil_moisture_9_to_27cm", "soil_moisture_27_to_81cm"),
  derived = c(FALSE, FALSE, TRUE, FALSE, FALSE, FALSE, TRUE, FALSE, FALSE, TRUE,
              TRUE, FALSE, TRUE, TRUE, FALSE, FALSE, TRUE, FALSE, FALSE, FALSE, FALSE, FALSE),
  stringsAsFactors = FALSE)

open_meteo_units <- setNames(
  c("°C", "%", "°C", "mm", "mm", "mm", "cm", "W/m²", "W/m²", "W/m²", "hPa", "hPa",
    "m/s", "°", "m/s", "%", "mm", rep("m³/m³", 5)), open_meteo_variables$name)

open_meteo_months <- function(start, end, today = Sys.Date()) {
  first <- max(start, open_meteo_first_day)
  last <- min(end - 1, today - 1)
  if (first > last) return(data.frame(month = character(), from = as.Date(character()),
                                      to = as.Date(character()), final = logical()))
  months <- seq(as.Date(format(first, "%Y-%m-01")), as.Date(format(last, "%Y-%m-01")), by = "month")
  month_end <- c(months[-1], seq(months[length(months)], by = "month", length.out = 2)[2]) - 1
  # always whole months (clipped to the archive start and to yesterday): one file per month
  # must never hold only the part of a month that a shorter window asked for
  from <- pmax(months, open_meteo_first_day)
  to <- pmin(month_end, today - 1)
  # the archive is extended continuously; treat a chunk as final two days after its end
  data.frame(month = format(months, "%Y-%m"), from = from, to = to,
             final = to == month_end & to <= today - 2)
}

open_meteo_url <- function(points, from, to, variables = open_meteo_variables$name) {
  paste0(open_meteo_endpoint,
         "?latitude=", paste(points$latitude, collapse = ","),
         "&longitude=", paste(points$longitude, collapse = ","),
         "&start_date=", from, "&end_date=", to,
         "&hourly=", paste(variables, collapse = ","),
         "&models=dwd_icon_d2&cell_selection=nearest&timezone=GMT&wind_speed_unit=ms&format=json")
}

# Weighted call count of one request as counted by Open-Meteo (pricing page, read 1 Dec 2026):
# every location counts; more than 10 variables count variables/10; more than 7 days count days/7.
open_meteo_calls <- function(points, variables, days) {
  points * max(1, variables / 10) * max(1, days / 7)
}

open_meteo_validate <- function(body, points, chunk) {
  if (!is.null(body$latitude)) body <- list(body)
  starts <- as.POSIXct(chunk$from, tz = "UTC")
  ends <- as.POSIXct(chunk$to + 1, tz = "UTC")
  times <- format(seq(starts, ends - 3600, by = "hour"), "%Y-%m-%dT%H:%M", tz = "UTC")
  hours <- vapply(body, function(point) length(point$hourly$time), integer(1))
  received <- if (length(hours)) min(hours) else 0L
  invalid <- function(detail) list(hours = received, detail = detail)
  if (length(body) != nrow(points) || any(hours != length(times))) {
    return(invalid(sprintf("%d of %d points, %d of %d hours at the least complete point",
                           length(body), nrow(points), received, length(times))))
  }
  numeric_field <- function(name) {
    vapply(body, function(point) {
      value <- point[[name]]
      if (is.numeric(value) && length(value) == 1L) value else NA_real_
    }, numeric(1))
  }
  lat <- numeric_field("latitude")
  lon <- numeric_field("longitude")
  delta <- pmax(abs(lat - points$latitude), abs(lon - points$longitude))
  on_regular_grid <- abs(lat - round(lat * 50) / 50) <= 0.001 &
                     abs(lon - round(lon * 50) / 50) <= 0.001
  if (anyNA(delta) || !all(delta <= 0.001 | (on_regular_grid & delta <= 0.011))) {
    return(invalid("Returned coordinates do not match the requested points"))
  }
  for (i in seq_along(body)) {
    point <- body[[i]]
    if ((!is.null(point$location_id) && !isTRUE(point$location_id == i - 1L)) ||
        !isTRUE(point$utc_offset_seconds == 0) ||
        !identical(unlist(point$hourly$time, use.names = FALSE), times)) {
      return(invalid(sprintf("Unexpected location or UTC time axis at point %d", i)))
    }
    for (variable in names(open_meteo_units)) {
      values <- unlist(point$hourly[[variable]], use.names = FALSE)
      if (!identical(point$hourly_units[[variable]], open_meteo_units[[variable]]) ||
          length(values) != length(times) || !is.numeric(values) || !all(is.finite(values)) ||
          (variable == "precipitation" && any(values < 0))) {
        return(invalid(sprintf("Invalid %s values or units at point %d", variable, i)))
      }
    }
  }
  list(hours = received, detail = "",
       cells = data.frame(month = chunk$month, cell_index = points$cell_index,
                          returned_latitude = lat, returned_longitude = lon, elevation = numeric_field("elevation")))
}

open_meteo_publish_coverage <- function(path, coverage, chunk, points, checked) {
  cells <- sub("\\.json\\.gz$", "_cells.csv", path)
  write.csv(checked$cells, paste0(cells, ".partial"), row.names = FALSE)
  if (!file.rename(paste0(cells, ".partial"), cells)) stop("Could not publish ", cells)
  info <- file.info(path)
  month_start <- as.Date(paste0(chunk$month, "-01"))
  last_day <- seq(month_start, by = "month", length.out = 2)[2] - 1
  record <- list(schema_version = 1L, month = chunk$month, from = format(chunk$from), to = format(chunk$to),
                 hours = checked$hours, complete = chunk$to == last_day, points = nrow(points),
                 bytes = info$size, modified = floor(as.numeric(info$mtime)))
  jsonlite::write_json(record, paste0(coverage, ".partial"), auto_unbox = TRUE, digits = NA)
  if (!file.rename(paste0(coverage, ".partial"), coverage)) stop("Could not publish ", coverage)
}

open_meteo_check_cached <- function(path, coverage, chunk, points) {
  if (!file.exists(path)) return(FALSE)
  record <- if (file.exists(coverage)) {
    tryCatch(jsonlite::read_json(coverage, simplifyVector = TRUE), error = function(e) NULL)
  } else NULL
  info <- file.info(path)
  if (isTRUE(record$schema_version == 1L && record$from == format(chunk$from) &&
             record$to == format(chunk$to) && record$points == nrow(points) &&
             record$bytes == info$size && record$modified == floor(as.numeric(info$mtime)))) {
    return(TRUE)
  }
  checked <- tryCatch(
    open_meteo_validate(jsonlite::fromJSON(gzfile(path), simplifyVector = FALSE), points, chunk),
    error = function(e) NULL)
  if (is.null(checked) || nzchar(checked$detail)) return(FALSE)
  open_meteo_publish_coverage(path, coverage, chunk, points, checked)
  TRUE
}

retrieve_open_meteo <- function(data_dir, box, start, end, per_hour = 4500) {
  stop("Weather acquisition moved to MeteoDock; HyMoSim does not download or mirror provider data.", call. = FALSE)
}
