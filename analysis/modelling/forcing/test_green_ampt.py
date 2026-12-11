import unittest
import numpy as np
from analysis.modelling.forcing.green_ampt import step


class GreenAmptTests(unittest.TestCase):
    def test_supply_limited_and_saturated_soil(self):
        excess, total = step([1, 10], [0, 0], [20, 2], [30, 0], hours=1)
        np.testing.assert_allclose(excess, [0, 8])
        np.testing.assert_allclose(total, [1, 2])

    def test_ponding_solution_closes_mass_and_implicit_equation(self):
        excess, total = step([100], [0], [10], [20], hours=1)
        ponded = 10*20/(100-10)
        remaining = 1-ponded/100
        self.assertAlmostEqual(float(total[0]-ponded-20*np.log((total[0]+20)/(ponded+20))), 10*remaining, places=7)
        self.assertAlmostEqual(float(total[0]+excess[0]), 100)

    def test_repeated_rain_has_no_negative_losses_and_dry_period_has_no_reset(self):
        cumulative=np.zeros(4)
        for rain in ([0,1,10,40], [0,0,0,0], [1,2,20,60]):
            excess, updated=step(rain,cumulative,[0,1,10,100],[0,20,30,40])
            self.assertTrue(np.all(updated >= cumulative))
            np.testing.assert_allclose(updated-cumulative+excess, rain)
            cumulative=updated

    def test_invalid_inputs_are_rejected(self):
        for value in ([-1], [float("nan")]):
            with self.assertRaises(ValueError): step(value,[0],[1],[2])
