"""python3 -m unittest analysis.modelling.dynamic.itzi.test_outlet"""

import tempfile
import unittest
from pathlib import Path

import numpy as np

from analysis.model_core import case_layers
from analysis.modelling.dynamic.itzi import outlet

B101 = (483760.0, 5637690.0, 491890.0, 5645190.0)   # station 101 envelope, outlet cell (487955, 5637695)
B124 = (480710.0, 5644750.0, 483050.0, 5646180.0)   # station 124 envelope, outlet cell (480715, 5645415)


class OutletTest(unittest.TestCase):
    def test_edges_of_real_catchments(self):
        self.assertEqual(outlet.outlet_edge(487955.0, 5637695.0, B101), "south")
        self.assertEqual(outlet.outlet_edge(480715.0, 5645415.0, B124), "west")

    def test_opening_is_10_m_at_every_cell_size(self):
        for step in (10, 5, 2, 1):
            cells = outlet.opening_cells("south", B101, step, 487955.0)
            self.assertEqual(len(cells) * step, 10)
            rows = {r for r, _ in cells}
            self.assertEqual(rows, {int(round((B101[3] - B101[1]) / step)) - 1})
            x0 = B101[0] + min(c for _, c in cells) * step
            self.assertEqual(x0, 487950.0)                   # same 10 m cell as the delineation
        for step in (10, 5, 1):
            cells = outlet.opening_cells("west", B124, step, 5645415.0)
            self.assertEqual(len(cells) * step, 10)
            self.assertEqual({c for _, c in cells}, {0})
            y_top = B124[3] - min(r for r, _ in cells) * step
            self.assertEqual(y_top, 5645420.0)

    def test_edge_cell_and_crossing_strip_on_every_side(self):
        step, bounds = 10.0, (0.0, 0.0, 100.0, 60.0)      # 6 rows x 10 columns
        cells = {"south": (5, 4), "north": (0, 4), "west": (2, 0), "east": (2, 9)}
        along = {"south": 45.0, "north": 45.0, "west": 35.0, "east": 35.0}
        inward = {"south": (0, 1), "north": (0, -1), "west": (1, 0), "east": (-1, 0)}
        for edge, cell in cells.items():
            self.assertEqual(outlet.edge_cell(edge, bounds, step, along[edge]), cell)
            self.assertEqual(len(outlet.neighbours_on_edge(edge, cell, (6, 10))), 3)
            w, s_, e, n = outlet.crossing_strip(edge, bounds, step, cell)
            xs, ys = np.meshgrid(np.arange(w, e) + .5, np.arange(n, s_, -1) - .5)   # 1 m raster, rows north to south
            ground = inward[edge][0] * xs + inward[edge][1] * ys                    # rises into the domain
            inside, outside = outlet.split_strip(ground, edge)
            self.assertEqual(inside.size, outside.size)
            self.assertGreater(inside.min(), outside.max(), edge)
            cw, cs, ce, cn = outlet.cell_bounds(bounds, step, cell)
            self.assertTrue(w <= cw and ce <= e and s_ <= cs and cn <= n)
        self.assertEqual(outlet.outlet_cell({"boundary": {"edge": "south", "cell_column": 4},
                                             "grid": {"north": 60, "south": 0, "step": 10}}), (5, 4))
        self.assertEqual(outlet.outlet_cell({"boundary": {"edge": "west", "cell_row": 2, "cell_column": 0},
                                             "grid": {"north": 60, "south": 0, "step": 10}}), (2, 0))

    def test_outlet_not_on_edge_is_rejected(self):
        with self.assertRaises(ValueError):
            outlet.outlet_edge(485000.0, 5640000.0, B101)

    def test_layers_roundtrip(self):
        grid = {"west": 0.0, "south": 0.0, "east": 30.0, "north": 20.0, "step": 10.0, "epsg": 25832}
        a = np.array([[1.0, 2.0, -9999.0], [4.0, 5.0, 6.0]])
        with tempfile.TemporaryDirectory() as d:
            case_layers.write_layers(Path(d), grid, {"elevation": a})
            self.assertTrue(case_layers.has_layers(Path(d)))
            b = case_layers.read_layer(Path(d), "elevation")
            with self.assertRaises(ValueError):
                case_layers.write_layers(Path(d), grid, {"mask": np.zeros((3, 3))})
        self.assertTrue(np.isnan(b[0, 2]) and b[1, 2] == 6.0)


if __name__ == "__main__":
    unittest.main()
