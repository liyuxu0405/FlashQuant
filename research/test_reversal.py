import unittest
import numpy as np
from research.independent import RAW
from research.reversal import signals, limit_fills, first_exit, mtm, simulate
from research.replay import market


class ReversalTests(unittest.TestCase):
    def test_confirmation_not_future_high(self):
        data = np.array(
            [
                (0, 100, 1, -1, 0),
                (10, 101, 1, 0, 0),
                (20, 99, 1, 0, 0),
                (30, 200, 1, 0, 0),
            ],
            dtype=RAW,
        )
        self.assertEqual(list(signals(data))[-1], (0, -1, 2, "confirm"))
        data["t"][2:] += 30000
        self.assertEqual(len(list(signals(data))), 2)

    def test_no_shared_volume_across_levels(self):
        data = np.array([(0, 1, 1, 0, 0), (201, 0.95, 350, 0, 1)], dtype=RAW)
        self.assertEqual(len(list(limit_fills(data, 0, 1.0, 1, 1, 0.0001, 5))), 1)
        data["maker"][1] = 0
        self.assertFalse(list(limit_fills(data, 0, 1.0, 1, 1, 0.0001, 5)))

    def test_stop_fixed_after_add(self):
        p = np.array([1.0, 0.985, 0.947, 0.98])
        self.assertEqual(first_exit(p, 1, 4, 1, 0.986, 1.0), 2)
        self.assertEqual(first_exit(2 - p, 1, 4, -1, 1.014, 1.0), 2)

    def test_short_funding_and_mtm(self):
        t = np.array([1, 2, 3])
        p = np.array([1.0, 1.1, 0.9])
        b = mtm(t, p, [(0, 100, 1.0, 0.0005)], 2, -1, 0.0, [(2, 0.01)])
        self.assertAlmostEqual(b["charge"], -1.1)
        self.assertAlmostEqual(b["net"], 10 + 1.1 - 0.05 - 0.045)
        self.assertAlmostEqual(min(x[1] for x in b["lows"]), -8.95)

    def test_reaction_delay_and_gap(self):
        data = np.array(
            [
                (0, 1, 1, -1, 0),
                (200, 1, 1, 0, 1),
                (700, 1, 1, 0, 0),
                (800, 0.98, 1, 0, 1),
                (1000, 1.04, 1, 0, 0),
                (1500, 1.06, 1, 0, 0),
            ],
            dtype=RAW,
        )
        r = simulate(data, "AINUSDT", market("AINUSDT"), [], 0, -1, 0, "direct", "base")
        self.assertEqual(r["reason"], "target")
        self.assertLess(r["lead_mtm"]["net"], 0)
        self.assertLess(r["copy_mtm"]["net"], 0)

    def test_no_third_order_when_two_selected(self):
        data = np.array([(0, 1, 1, 0, 0), (201, 0.95, 10000, 0, 1)], dtype=RAW)
        full = list(limit_fills(data, 0, 1.0, 1, 1, 0.0001, 5))
        two = list(limit_fills(data, 0, 1.0, 1, 1, 0.0001, 5, True))
        self.assertEqual(len(full), 2)
        self.assertEqual(two, full[:1])
