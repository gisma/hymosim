"""Outlet geometry on a case grid, independent of GDAL.

The catchments come from a 10 m D8 delineation; the outlet ("calculation cell") is the centre of a
10 m cell next to one side of the catchment envelope. On a case grid with any cell size the open
boundary covers the same 10 m of that side, so that the opening does not change with resolution.
"""

import math

DELINEATION_STEP = 10.0
EDGES = ("west", "south", "east", "north")


def outlet_edge(x, y, bounds, tolerance=DELINEATION_STEP):
    """Side of the envelope (west, south, east, north) that the outlet cell centre lies on."""
    west, south, east, north = bounds
    distance = {"west": x - west, "south": y - south, "east": east - x, "north": north - y}
    near = [e for e in EDGES if 0 <= distance[e] < tolerance]
    if len(near) != 1:
        raise ValueError(f"Outlet ({x}, {y}) is not on exactly one envelope side: {distance}")
    return near[0]


def edge_line(edge, bounds, along, half_width):
    """End points of a segment on the envelope side, centred on 'along' (x for south/north, y for west/east)."""
    west, south, east, north = bounds
    if edge in ("south", "north"):
        fixed = south if edge == "south" else north
        return (along - half_width, fixed), (along + half_width, fixed)
    fixed = west if edge == "west" else east
    return (fixed, along - half_width), (fixed, along + half_width)


def opening_cells(edge, bounds, step, along, opening=DELINEATION_STEP):
    """(row, col) indices of the boundary cells that form the open outlet.

    The opening is the 10 m delineation cell containing 'along' on that side (grid aligned to 10 m).
    """
    west, south, east, north = bounds
    height, width = int(round((north - south) / step)), int(round((east - west) / step))
    if edge in ("south", "north"):
        start = west + math.floor((along - west) / opening) * opening
        cols = range(int(round((start - west) / step)), int(round((start + opening - west) / step)))
        row = height - 1 if edge == "south" else 0
        cells = [(row, c) for c in cols]
    else:
        upper = north - math.floor((north - along) / opening) * opening   # northern bound of the 10 m cell
        rows = range(int(round((north - upper) / step)), int(round((north - upper + opening) / step)))
        col = 0 if edge == "west" else width - 1
        cells = [(r, col) for r in rows]
    if not cells or any(not (0 <= r < height and 0 <= c < width) for r, c in cells):
        raise ValueError("The outlet opening falls outside the grid")
    return cells


def outward(edge):
    """Unit vector pointing out of the domain across the given side (x, y)."""
    return {"west": (-1, 0), "south": (0, -1), "east": (1, 0), "north": (0, 1)}[edge]


def edge_cell(edge, bounds, step, along):
    """(row, col) of the grid cell on the given side that contains 'along'."""
    west, south, east, north = bounds
    height, width = int(round((north - south) / step)), int(round((east - west) / step))
    if edge in ("south", "north"):
        cell = (height - 1 if edge == "south" else 0, int((along - west) // step))
    else:
        cell = (int((north - along) // step), 0 if edge == "west" else width - 1)
    if not (0 <= cell[0] < height and 0 <= cell[1] < width):
        raise ValueError("The outlet crossing lies outside the grid side")
    return cell


def neighbours_on_edge(edge, cell, shape):
    """The cell and its two neighbours along the side, clipped to the grid."""
    row, col = cell
    if edge in ("south", "north"):
        return [(row, c) for c in range(max(0, col - 1), min(shape[1], col + 2))]
    return [(r, col) for r in range(max(0, row - 1), min(shape[0], row + 2))]


def cell_bounds(bounds, step, cell):
    west, _, _, north = bounds
    row, col = cell
    return west + col * step, north - (row + 1) * step, west + (col + 1) * step, north - row * step


def crossing_strip(edge, bounds, step, cell):
    """Bounds of a 3-cell wide, 2-cell deep strip across the side at the outlet cell:
    one cell inside the domain and one outside, extending one cell to each side along it."""
    w, s, e, n = cell_bounds(bounds, step, cell)
    if edge == "south":
        return w - step, s - step, e + step, n
    if edge == "north":
        return w - step, s, e + step, n + step
    if edge == "west":
        return w - step, s - step, e, n + step
    return w, s - step, e + step, n + step


def split_strip(profile, edge):
    """Split a raster of crossing_strip (rows north to south) into (inside, outside) halves."""
    rows, cols = profile.shape
    if edge == "south":
        return profile[: rows // 2], profile[rows // 2:]
    if edge == "north":
        return profile[rows // 2:], profile[: rows // 2]
    if edge == "west":
        return profile[:, cols // 2:], profile[:, : cols // 2]
    return profile[:, : cols // 2], profile[:, cols // 2:]


def outlet_cell(manifest):
    """(row, col) of the open boundary cell recorded in a case manifest (case.json).

    Cases prepared before 30 November 2026 (station 101, south edge) record only the column.
    """
    b, g = manifest["boundary"], manifest["grid"]
    if "cell_row" in b:
        return int(b["cell_row"]), int(b["cell_column"])
    if b["edge"] == "south":
        return int(round((g["north"] - g["south"]) / g["step"])) - 1, int(b["cell_column"])
    raise ValueError("The case manifest does not record the outlet row")
