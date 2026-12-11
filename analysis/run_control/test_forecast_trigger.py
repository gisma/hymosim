"""Native-cell rolling depth semantics for the provisional forecast trigger."""

from datetime import datetime, timezone
import unittest

import numpy as np

from analysis.run_control.forecast_trigger import rolling_maxima


class TriggerTests(unittest.TestCase):
    def setUp(self):
        self.start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        ends = self.start.timestamp() + np.arange(1, 193)*900
        self.bounds = np.column_stack((ends-900, ends))

    def test_gross_rain_is_summed_within_each_native_cell_before_spatial_maximum(self):
        rain = np.zeros((192, 2))
        rain[4:8:2, 0] = 4
        rain[5:8:2, 1] = 4
        metrics = rolling_maxima(rain, self.bounds, self.start)
        self.assertEqual(metrics, {"max_1h_mm": 8, "max_6h_mm": 8})
        rain[4:8, 0] = 4
        self.assertEqual(rolling_maxima(rain, self.bounds, self.start)["max_1h_mm"], 16)

    def test_past_and_beyond_lookahead_are_excluded_and_missing_coverage_rejected(self):
        now = datetime(2026, 1, 1, 6, tzinfo=timezone.utc)
        rain = np.zeros((192, 1))
        rain[:24] = 100
        rain[120:] = 100
        self.assertEqual(rolling_maxima(rain, self.bounds, now), {"max_1h_mm": 0, "max_6h_mm": 0})
        with self.assertRaisesRegex(ValueError, "cover"):
            rolling_maxima(rain, self.bounds, datetime(2026, 1, 2, 6, tzinfo=timezone.utc))
        rain[30] = -1
        with self.assertRaisesRegex(ValueError, "negative"):
            rolling_maxima(rain, self.bounds, now)
