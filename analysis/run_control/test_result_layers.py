"""python3 -m unittest analysis.run_control.test_result_layers"""

from datetime import datetime
import gzip
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

from analysis.run_control import result_layers


def ascii(path, values):
    rows, cols = values.shape
    with open(path, "w", encoding="ascii") as f:
        f.write(f"ncols {cols}\nnrows {rows}\nxllcorner 0\nyllcorner 0\ncellsize 10\nNODATA_value -9999\n")
        np.savetxt(f, values, fmt="%.3f")


class ResultLayersTest(unittest.TestCase):
    def test_lisflood_faces_to_cell_edges_and_throughflow(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            res, out = d / "results", d / "out"
            res.mkdir()
            # 2 x 3 cells; water enters cell (1, 1) from the west (0.02) and the north (0.03), leaves south (0.05)
            qx = np.zeros((2, 4)); qx[1, 1] = 0.02            # face between columns 0 and 1
            qy = np.zeros((3, 3)); qy[1, 1] = 0.03; qy[2, 1] = 0.05
            for i in range(2):
                ascii(res / f"res-{i:04d}.wd", np.full((2, 3), 0.1 * i))
                ascii(res / f"res-{i:04d}.Qx", qx)
                ascii(res / f"res-{i:04d}.Qy", qy)
            names = result_layers.lisflood_layers(res, out, datetime(2026, 10, 8, 5, 10), 300, (2, 3))
            self.assertEqual(names, ["water_depth", "flow_east", "flow_south"])
            meta = json.loads((out / "flow_east/layer.json").read_text())
            self.assertEqual(meta["times"], ["2026-10-08T05:10:00+00:00", "2026-10-08T05:15:00+00:00"])
            east = np.frombuffer(gzip.open(out / "flow_east/000.f32.gz").read(), "<f4").reshape(2, 3)
            south = np.frombuffer(gzip.open(out / "flow_south/000.f32.gz").read(), "<f4").reshape(2, 3)
            self.assertAlmostEqual(float(east[1, 0]), 0.02, places=6)    # east edge of (1, 0)
            self.assertAlmostEqual(float(south[0, 1]), 0.03, places=6)   # south edge of (0, 1)
            q = result_layers.throughflow(east.astype(float), south.astype(float))
            self.assertAlmostEqual(float(q[1, 1]), 0.05, places=6)


if __name__ == "__main__":
    unittest.main()
