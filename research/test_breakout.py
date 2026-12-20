import unittest
import numpy as np
from research.breakout import account, filters, simulate
from research.breakout_report import measures
from research.replay import market


class BreakoutTests(unittest.TestCase):
    def test_later_ticks_cannot_change_decision(self):
        t = np.array([0, 60000, 120000, 180000, 180001])
        p = np.array([1.0, 0.99, 1.1, 1.05, 0.1])
        q = np.array([10.0, 1.0, 50.0, 1.0, 1e9])
        self.assertEqual(filters(t, p, q, 0), (1.05, 1.0, False, False))
        self.assertEqual(filters(t, p, q, 0), filters(t[:-1], p[:-1], q[:-1], 0))

    def test_funding_boundaries(self):
        t = np.array([1, 2, 3, 4, 5])
        p = np.ones(5)
        a = account(t, p, 1, 3, 100, 0, [(2, 0.01), (3, 0.002), (4, -0.001), (5, 0.1)])
        self.assertAlmostEqual(a["charge"], 0.1)
        self.assertAlmostEqual(a["net"], -0.2)
        self.assertAlmostEqual(min(v for _, v in a["lows"]), -0.25)

    def test_close_check_and_protection(self):
        t = np.array(
            [0, 180000, 180201, 180701, 360201, 360402, 360902, 1980401, 1980901]
        )
        p = np.array([1.0, 1.02, 1.02, 1.02, 0.999, 1.0, 1.0, 1.1, 1.1])

        def go():
            return simulate(
                t, p, 0, (1.02, 1.0, False, False), market("AINUSDT"), [], "base", True
            )

        self.assertEqual(go()["reason"], "exit3")
        p[4] = 0.91
        self.assertEqual(go()["reason"], "stop")

    def test_drawdown_and_increment(self):
        t = np.arange(5)
        p = np.array([1.0, 1.2, 0.91, 1.0, 1.1])
        a = account(t, p, 0, 4, 100, 0, [])
        r = dict(symbol="X", start=0, date="d", lead_mtm=a)
        m = measures([r], [r], "lead", ["d"])
        self.assertAlmostEqual(m["dd_pct"], 100 * 29 / 1019.95)
        self.assertEqual(m["delta"], 0)
        self.assertEqual(m["delta_ci"], [0, 0])


class ExitTests(unittest.TestCase):
    def test_lock_needs_prior_gain(self):
        from research.exit_check import trigger

        self.assertEqual(
            trigger(np.array([0.001, 0.04, 0.001]), "lock"), (None, "timeout")
        )
        self.assertEqual(trigger(np.array([0.001, 0.06, 0.001]), "lock"), (2, "lock"))

    def test_extend_tracks_running_high(self):
        from research.exit_check import trigger

        self.assertEqual(
            trigger(np.array([0.01, 0.105, 0.16, 0.12, 0.10]), "extend"), (4, "extend")
        )
        self.assertEqual(trigger(np.array([0.01, -0.06, 0.17]), "extend"), (1, "stop"))
