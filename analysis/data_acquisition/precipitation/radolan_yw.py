"""Read 900 by 900 binary DWD YW archives as five-minute UTC depths."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import tarfile

import numpy as np

# GDAL is imported where the transformations need it, so decode() works without it.

INTERVAL = timedelta(minutes=5)
RADAR_GRID = (-523462.2, 1000.0, 0.0, -3758645.0, 0.0, -1000.0)
MEMBER = re.compile(r"raa01-yw_10000-(\d{10})-dwd---bin")


def radar_crs():
    from osgeo import osr
    result = osr.SpatialReference()
    result.ImportFromProj4("+proj=stere +lat_0=90 +lat_ts=60 +lon_0=10 +R=6370040 +units=m +no_defs")
    result.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return result


def decode(binary):
    header_bytes, marker, data = binary.partition(b"\x03")
    header = header_bytes.decode("ascii")
    if not marker or not header.startswith("YW") or header[8:13] != "10000":
        raise ValueError("Expected a DWD YW composite")
    shape = re.search(r"GP\s*(\d+)x\s*(\d+)", header)
    interval = re.search(r"INT\s*(\d+)", header)
    precision = re.search(r"PR\s*E([+-]\d+)", header)
    if not shape or shape.groups() != ("900", "900") or not interval or interval[1] != "5" or not precision:
        raise ValueError("Expected a binary 900 by 900 YW field with a five-minute interval")
    if len(data) != 900 * 900 * 2:
        raise ValueError("Unexpected YW binary payload length")
    end = datetime.strptime(header[13:17] + header[2:8], "%m%y%d%H%M").replace(tzinfo=timezone.utc)
    values = np.frombuffer(data, dtype="<u2").reshape(900, 900)[::-1]
    flags = (values >> 12).astype(np.uint8)
    depths = (values & 0x0FFF).astype(np.float32) * 10.0 ** int(precision[1])
    depths[(values & 0xE000) != 0] = np.nan
    return end, depths, flags


def crop_window(grid):
    from osgeo import osr
    from analysis.model_core.build_domain import reference
    transformer = osr.CoordinateTransformation(reference(grid.epsg), radar_crs())
    corners = [transformer.TransformPoint(x, y)[:2]
               for x in (grid.west, grid.east) for y in (grid.south, grid.north)]
    x, y = np.asarray(corners).T
    columns = np.floor((x - RADAR_GRID[0]) / 1000).astype(int)
    rows = np.floor((RADAR_GRID[3] - y) / 1000).astype(int)
    return slice(max(0, rows.min()-1), min(900, rows.max()+2)), slice(
        max(0, columns.min()-1), min(900, columns.max()+2))


def member_stamp(interval_end):
    """YW file time stamp for the 5-minute interval that ends at interval_end.

    DWD: "Der Zeitstempel der 5min-Produkte beschreibt immer den Anfangszeitpunkt der
    Messung" (RADKLIM-Kompositformat 1.0, product table, note 1). Checked against RW and
    against 36 DWD gauges with analysis/data_acquisition/precipitation/check_yw_timing.py.
    """
    return interval_end - INTERVAL


def event_records(directory: Path, start, end, window):
    """Yield (interval_end, depths, flags, archive, member) for every interval in (start, end]."""
    if start.tzinfo != timezone.utc or end.tzinfo != timezone.utc or end <= start:
        raise ValueError("Specify an increasing UTC time window")
    for stamp in (start, end):
        if stamp.minute % 5 or stamp.second or stamp.microsecond:
            raise ValueError("Window endpoints must align to five minutes")

    target = start + INTERVAL                      # interval end
    while target <= end:
        wanted = member_stamp(target)              # file stamp = interval start
        short, long = wanted.strftime("%y%m%d"), wanted.strftime("%Y%m%d")
        candidates = [directory / f"YW-{stamp}.tar.gz" for stamp in (short, long)]
        archive = next((path for path in candidates if path.is_file()), None)
        if archive is None:
            raise FileNotFoundError(f"No binary YW archive for {long}")
        with tarfile.open(archive, mode="r|gz") as daily:
            for member in daily:
                match = MEMBER.fullmatch(Path(member.name).name)
                if not match:
                    continue
                stamp = datetime.strptime(match[1], "%y%m%d%H%M").replace(tzinfo=timezone.utc)
                if not member_stamp(start + INTERVAL) <= stamp <= member_stamp(end):
                    continue
                if stamp != wanted:
                    raise ValueError(f"Missing or duplicated YW interval starting at {wanted}")
                decoded_time, depths, flags = decode(daily.extractfile(member).read())
                if decoded_time != stamp:
                    raise ValueError(f"YW header time disagrees with {member.name}")
                yield target, depths[window].copy(), flags[window].copy(), archive.name, member.name
                target += INTERVAL
                wanted = member_stamp(target)
                if target > end:
                    break
        if target <= end and wanted.strftime("%Y%m%d") == long:
            raise ValueError(f"Missing YW interval starting at {wanted}")