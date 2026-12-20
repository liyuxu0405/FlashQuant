import unittest
import numpy as np
from research.dip_report import context, gates
from research.dip_tape import snapshot
from research.independent import RAW
from research.reversal import simulate
from research.replay import market


class DipTest(unittest.TestCase):
    def test_time_boundary(self):
        ts = 1200000
        self.assertEqual(
            context(
                ts, {1080000: 1, 1140000: -1}, {600000: 10, 900000: 5, 1200000: 100}
            ),
            (1, -0.5),
        )
        self.assertEqual(
            context(ts + 1000, {1140000: -1}, {900000: 10, 1200000: 1}), (-1, None)
        )

    def test_tape_boundary(self):
        data = np.array(
            [
                (0, 1, 1200, 0, 0),
                (1, 1, 1300, 0, 1),
                (100, 1, 99, 0, 1),
                (200, 0.99, 100, 0, 1),
                (5001, 1.01, 200, 0, 0),
                (5101, 0.8, 1e7, 0, 1),
            ],
            dtype=RAW,
        )
        x = snapshot(data, 2, 4)
        self.assertEqual(x, snapshot(data[:-1], 2, 4))
        self.assertTrue(gates(x, None, None)["joint"])
        self.assertFalse(gates(x, None, None)["oi"])
        self.assertFalse(gates(x, None, None)["btc"])
        self.assertEqual(snapshot(data, 2, 2)["near"], x["near"])
        with self.assertRaises(ValueError):
            snapshot(data, 2, 5)

    def test_timer_execution(self):
        data = np.array(
            [
                (0, 1, 1, 1, 0),
                (100, 1, 2, 0, 1),
                (5150, 0.94, 1, 0, 1),
                (5201, 1, 10, 0, 1),
                (5701, 1, 1, 0, 1),
                (6000, 1.02, 1, 0, 1),
                (6200, 1.02, 1, 0, 1),
                (6700, 1.02, 1, 0, 1),
            ],
            dtype=RAW,
        )
        args = (data, "AINUSDT", market("AINUSDT"), [], 0, 1, 1, "ladder", "base")
        x = simulate(*args, decision_ms=5001)
        self.assertEqual(x["entry_ms"], 5201)
        with self.assertRaises(ValueError):
            simulate(*args, decision_ms=5199)


class AttributionTests(unittest.TestCase):
    def test_costs_on_market_and_limit(self):
        t = [0, 200, 450, 700, 950, 1000, 1200, 1700]
        p = [1.0, 1.0, 0.985, 0.999, 0.985, 1.03, 1.02, 1.01]
        data = np.array(
            [(ts, price, 10000, 0, 1) for ts, price in zip(t, p)], dtype=RAW
        )
        costs = {}
        result = simulate(
            data,
            "AINUSDT",
            market("AINUSDT"),
            [(800, 0.001)],
            0,
            1,
            0,
            "ladder",
            "base",
            cost_log=costs,
        )
        self.assertEqual(result["levels"], 2)
        for a in ("lead", "copy"):
            self.assertGreater(costs[a]["slippage"], 0)
            self.assertAlmostEqual(
                result[a + "_mtm"]["net"],
                costs[a]["gross"]
                - costs[a]["fee"]
                - costs[a]["slippage"]
                - result[a + "_mtm"]["charge"],
            )
