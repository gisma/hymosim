"""Provisional heavy-rain trigger from a validated adapter export, before losses."""

from datetime import datetime, timezone

import numpy as np


def rolling_maxima(depths, bounds, now, lookahead_hours=24):
    """Maximum complete 1 h / 6 h depth per native cell in the future window.

    Fifteen-minute interval depths are summed within each cell first. Taking a
    spatial maximum before the temporal sum could combine different storms.
    """
    depths, bounds = np.asarray(depths, float), np.asarray(bounds, float)
    if depths.ndim != 2 or not depths.shape[1] or bounds.shape != (len(depths), 2):
        raise ValueError("Invalid trigger precipitation dimensions.")
    if not np.isfinite(depths).all() or (depths < 0).any() or not np.isfinite(bounds).all():
        raise ValueError("Trigger precipitation is missing or negative.")
    if not np.all(bounds[:, 1]-bounds[:, 0] == 900) or not np.all(bounds[1:, 0] == bounds[:-1, 1]):
        raise ValueError("Trigger input must contain contiguous fifteen-minute intervals.")
    stamp = now.timestamp()
    limit = stamp + lookahead_hours * 3600
    if bounds[0, 0] > stamp or bounds[-1, 1] < limit:
        raise ValueError("Forecast does not cover the trigger lookahead.")
    cumulative = np.concatenate((np.zeros((1, depths.shape[1])), np.cumsum(depths, axis=0)), axis=0)
    result = {}
    for hours in (1, 6):
        count = hours * 4
        windows = cumulative[count:] - cumulative[:-count]
        eligible = (bounds[:-count+1, 0] >= stamp) & (bounds[count-1:, 1] <= limit)
        if not eligible.any():
            raise ValueError("No complete future trigger window.")
        result[f"max_{hours}h_mm"] = float(windows[eligible].max())
    return result


def assess(data, case, bundle, policy, *, now=None):
    from netCDF4 import Dataset
    from analysis.data_acquisition.precipitation import shared_weather
    from analysis.data_acquisition.precipitation.event_fields import CaseGrid, utm32_to_lonlat
    from analysis.data_acquisition.precipitation.icon_fields import assign_cells
    moment = now or datetime.now(timezone.utc)
    manifest = shared_weather.read_forecast_bundle(bundle)
    grid = CaseGrid(data, case)
    lon, lat = utm32_to_lonlat(grid.x, grid.y)
    with Dataset(shared_weather.payload(bundle, manifest, "grid")) as source:
        used = np.unique(assign_cells(lon, lat, np.asarray(source["vlon"][:]), np.asarray(source["vlat"][:])))
    with Dataset(shared_weather.payload(bundle, manifest, "data")) as source:
        depths = np.asarray(source["precipitation_depth"][:, used], dtype=float)
        bounds = np.asarray(source["interval_time_bounds"][:], dtype=float)
    metrics = rolling_maxima(depths, bounds, moment, policy["lookahead_hours"])
    return {**metrics, "triggered": metrics["max_1h_mm"] >= policy["threshold_1h_mm"]
            or metrics["max_6h_mm"] >= policy["threshold_6h_mm"],
            "native_cells": len(used), "spatial_support": "native ICON cells containing active model-cell centres",
            "forecast_reference_time_utc": manifest["forecast_reference_time_utc"],
            "assessed_utc": moment.isoformat(), "approval": policy["approval"]}
