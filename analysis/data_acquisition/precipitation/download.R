dwd_root <- "https://opendata.dwd.de"

index_links <- function(base) {
  page <- rawToChar(curl::curl_fetch_memory(base, handle = curl::new_handle(
    failonerror = TRUE, connecttimeout = 15, timeout = 90
  ))$content)
  links <- regmatches(page, gregexpr('href="[^"]+"', page))[[1]]
  unique(substring(links, 7L, nchar(links) - 1L))
}

download_files <- function(urls, paths, refresh = rep(FALSE, length(urls)), batch_size = 24L) {
  needed <- refresh | !file.exists(paths) | file.size(paths) == 0
  if (!any(needed)) return(invisible(rep(TRUE, length(paths))))
  for (directory in unique(dirname(paths[needed]))) {
    dir.create(directory, recursive = TRUE, showWarnings = FALSE)
  }
  pending <- which(needed)
  temporary <- paste0(paths[pending], ".partial")
  on.exit(unlink(temporary))
  batches <- split(seq_along(pending), ceiling(seq_along(pending) / batch_size))
  for (batch in batches) {
    target <- pending[batch]
    scratch <- temporary[batch]
    outcome <- curl::multi_download(urls[target], scratch, progress = FALSE, resume = FALSE,
                                    timeout = 180, connecttimeout = 15, failonerror = TRUE)
    complete <- outcome$success & file.exists(scratch) & file.size(scratch) > 0
    complete[is.na(complete)] <- FALSE
    complete[complete] <- file.rename(scratch[complete], paths[target][complete])
    if (any(!complete)) {
      detail <- unique(outcome$error[!complete & !is.na(outcome$error)])
      warning("Could not retrieve ", sum(!complete), " of ", length(batch), " files. ",
              paste(head(detail, 2L), collapse = "; "))
    }
  }
  available <- file.exists(paths) & file.size(paths) > 0
  available[is.na(available)] <- FALSE
  invisible(available)
}
