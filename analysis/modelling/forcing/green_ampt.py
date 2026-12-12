"""Cell-based rainfall losses; no reinfiltration of downslope run-on."""

import numpy as np

LAYER_UNITS = {"saturated_conductivity": "mm/h", "suction_deficit": "mm",
               "impervious_fraction": "fraction"}


def effective_rain(rain, cumulative, conductivity, drive, impervious):
    impervious = np.asarray(impervious, float)
    if not np.isfinite(impervious).all() or ((impervious < 0) | (impervious > 1)).any():
        raise ValueError("Impervious fraction must be finite and within [0,1].")
    remaining, cumulative = step(rain, cumulative, conductivity, drive)
    return impervious * rain + (1 - impervious) * remaining, cumulative


def write_layers(root, grid, values, parameters):
    import gzip
    import json

    root.mkdir()
    for key, array in zip(LAYER_UNITS, values):
        with gzip.open(root / (key + ".f32.gz"), "wb", compresslevel=3) as stream:
            stream.write(grid.full(array).astype("<f4").tobytes())
    (root / "layers.json").write_text(json.dumps({
        "grid": {key: getattr(grid, key) for key in ("width", "height", "west", "north", "step")},
        "units": LAYER_UNITS,
        "parameters": parameters,
    }, allow_nan=False, indent=2))

# Working mineral-soil estimates from the HEC-RAS Green-Ampt reference table.
# Conductivity is converted from cm/h to mm/h; suction is a range midpoint in mm.
SOURCE = "https://www.hec.usace.army.mil/confluence/rasdocs/ras1dtechref/latest/overview-of-optional-capabilities/modeling-precipitation-and-infiltration/green-ampt"
TEXTURES = {"sand": (117.8, 35.1, .437), "loamy_sand": (29.9, 56.45, .437),
            "sandy_loam": (10.9, 110.15, .453), "loam": (3.4, 82.05, .463),
            "silt_loam": (6.5, 119.45, .501), "clay_loam": (1.0, 211.05, .464)}


def step(rain_mm, cumulative_mm, conductivity_mm_h, suction_deficit_mm, hours=1/12):
    """Exact constant-rain ponding time, followed by bounded implicit integration."""
    duration = np.asarray(hours, float)
    if duration.ndim != 0 or not np.isfinite(duration) or duration <= 0:
        raise ValueError("Green-Ampt duration must be a finite positive scalar.")
    hours = float(duration)
    rain, initial, conductivity, drive = np.broadcast_arrays(
        np.asarray(rain_mm, float), np.asarray(cumulative_mm, float),
        np.asarray(conductivity_mm_h, float), np.asarray(suction_deficit_mm, float))
    if hours <= 0 or any(not np.isfinite(v).all() or (v < 0).any() for v in (rain, initial, conductivity, drive)):
        raise ValueError("Green-Ampt inputs must be finite and nonnegative.")
    rate = rain / hours
    infiltrated = np.minimum(rain, conductivity * hours)
    ordinary = (drive > 0) & (conductivity > 0)
    infiltrated = np.where(ordinary & (rate <= conductivity), rain, infiltrated)
    ponding = ordinary & (rate > conductivity)
    if ponding.any():
        k, a, r, f = (v[ponding] for v in (conductivity, drive, rate, initial))
        threshold = k * a / (r-k)
        until = np.maximum(0, threshold-f) / r
        prefix = np.minimum(hours, until) * r
        start = f + prefix
        remaining = np.maximum(0, hours-until)
        lo, hi = start.copy(), start + r * remaining
        for _ in range(35):
            middle = (lo+hi)/2
            elapsed = middle-start-a*np.log1p((middle-start)/(start+a))
            right = elapsed > k * remaining
            hi, lo = np.where(right, middle, hi), np.where(right, lo, middle)
        infiltrated[ponding] = np.minimum(rain[ponding], (lo+hi)/2-f)
    infiltrated = np.clip(infiltrated, 0, rain)
    return rain-infiltrated, initial+infiltrated


def parameters(data, case, grid):
    """Derive provisional spatial parameters from BFD50, field capacity and CORINE."""
    from pathlib import Path
    from osgeo import gdal, ogr
    from scipy.ndimage import distance_transform_edt
    from analysis.model_core.build_domain import Grid, raster_values, reference
    from spec import cases
    data = Path(data)
    definition = Grid(grid.west, grid.south, grid.west+grid.width*grid.step, grid.north, grid.step)
    domain = cases.paths(data, case).domain
    cover = raster_values(domain / "corine.tif", definition, "near")

    def polygons(path, attribute):
        source = ogr.Open(str(path))
        if source is None: raise ValueError("A required soil layer is missing.")
        layer = source.GetLayer()
        output = gdal.GetDriverByName("MEM").Create("", grid.width, grid.height, 1, gdal.GDT_Float32)
        output.SetGeoTransform(definition.transform); output.SetProjection(reference(25832).ExportToWkt())
        output.GetRasterBand(1).Fill(-9999)
        gdal.RasterizeLayer(output, [1], layer, options=["ATTRIBUTE="+attribute])
        values = output.ReadAsArray()
        return source, layer, values

    soil_source, soil_layer, soil = polygons(data / "static/soils/soil_groups.gpkg", "GEN_ID")
    capacity_source, capacity_layer, capacity = polygons(data / "static/soils/field_capacity_1m.gpkg", "STUFE")
    known = (soil > 0)
    if not known.any(): raise ValueError("The case has no mapped soil information.")
    # Soil maps omit settlement cores. Borrow the nearest mapped unit, explicitly
    # recording this extrapolation instead of treating absent soil as sealed ground.
    missing = (soil <= 0) & grid.mask
    distance, indices = distance_transform_edt(~known, return_indices=True)
    if ((distance*grid.step > 1000) & missing).any():
        raise ValueError("Soil coverage gap exceeds the permitted 1 km extrapolation.")
    soil = np.where(soil > 0, soil, soil[tuple(indices)])
    conductivity = np.full(soil.shape, np.nan); suction = conductivity.copy(); porosity = conductivity.copy()
    proxies, organic = {}, np.zeros(soil.shape, bool)
    for feature in soil_layer:
        identity = feature.GetField("GEN_ID")
        if identity is None or identity <= 0: continue
        selected = soil == identity
        if not (selected & grid.mask).any(): continue
        text = str(feature.GetField("UNTERGRUPPE") or "").lower()
        if "torf" in text:
            organic |= selected
            continue
        if "lösslehmarm" in text: texture = "sandy_loam"
        elif "lösslehmreich" in text or "löss" in text or "schluffig" in text: texture = "silt_loam"
        elif "basischen" in text: texture = "clay_loam"
        elif "sand" in text and "lehm" not in text: texture = "loamy_sand"
        else: texture = "loam"
        conductivity[selected], suction[selected], porosity[selected] = TEXTURES[texture]
        proxies[str(identity)] = texture
    # No mineral-soil Green-Ampt estimate is assigned to peat. The current model
    # conservatively treats mapped organic/water cells as saturated surface input.
    water = np.isin(cover, [411, 412, 511, 512]) | organic
    conductivity[water], suction[water], porosity[water] = 0, 0, .8
    if not np.isfinite(conductivity[grid.mask]).all():
        raise ValueError("Soil hydraulic parameter coverage is incomplete.")
    fraction = np.zeros(cover.shape)
    for classes, value in [([111],.9),([112],.5),([121,122,123,124],.8),([131,132,133],.5),([141,142],.1)]:
        fraction[np.isin(cover, classes)] = value
    # Initial field capacity is a labelled proxy, not a contemporaneous moisture observation.
    capacity_lookup = {11:.07, 12:.18, 20:.26, 30:.34, 40:.42, 50:.46}
    moisture = np.full(cover.shape, np.nan)
    for code, value in capacity_lookup.items(): moisture[capacity == code] = value
    valid = np.isfinite(moisture)
    if not valid.any(): raise ValueError("Initial field-capacity information is missing.")
    _, nearest = distance_transform_edt(~valid, return_indices=True)
    moisture = np.where(valid, moisture, moisture[tuple(nearest)])
    deficit = np.maximum(.01, porosity-np.minimum(moisture, porosity*.98))
    return (conductivity[grid.mask], (suction*deficit)[grid.mask], fraction[grid.mask],
            {"method": "green_ampt", "parameter_source": SOURCE, "soil": "HLNUG BFD50",
             "land_cover": "CORINE", "soil_texture_proxies": proxies,
             "initial_moisture": "HLNUG field-capacity class midpoint; assumed initial state",
             "soil_extrapolated_cells": int(missing.sum()), "saturated_organic_water_cells": int((water & grid.mask).sum()),
             "assumptions": ["Provisional substrate-to-texture proxies, not calibrated field parameters.",
                             "Mapped peat/water treated as saturated surface input; no peat storage model.",
                             "No downslope run-on infiltration, redistribution or evapotranspiration.",
                             "Hydraulic surface starts from the prepared case initial state."]})
