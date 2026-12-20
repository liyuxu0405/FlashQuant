import unittest
import numpy as np
from research.confirm import decision, execute


class ConfirmationTests(unittest.TestCase):
    def test_hold_needs_two_uninterrupted_seconds(self):
        t = np.array([0, 1, 1999, 2000, 2001, 4000, 4001, 30001])
        p = np.array([100, 102, 102, 100, 102, 102, 102, 90])
        self.assertEqual(decision("breakout", t, p, 0), 4001)
        self.assertIsNone(decision("breakdown", t, p, 0))

    def test_rejection_ignores_future(self):
        t = np.array([0, 10, 30000, 30001])
        p = np.array([100, 103, 99, 110])
        self.assertEqual(decision("rejection", t, p, 0), 30001)
        self.assertIsNone(decision("rejection", t, np.array([100, 101, 99, 110]), 0))

    def test_gap_execution_and_missed_copy(self):
        t = np.array([0, 200, 700, 1000, 1200, 1700])
        p = np.array([1, 1, 1.01, 0.97, 0.90, 0.80])
        trade = execute(t, p, 0, 1, 1, 5)
        self.assertEqual(trade["reason"], "stop")
        self.assertEqual(trade["status"], "slip")
        self.assertLess(trade["lead"], -9)
        self.assertEqual(trade["copy"], 0)
        with self.assertRaises(ValueError):
            execute(t[:4], p[:4], 0, 1, 1, 5)

    def test_flat_market_cost(self):
        t = np.array([0, 200, 700, 180400, 180900])
        trade = execute(t, np.ones(len(t)), 0, -1, 1, 1, 5)
        self.assertAlmostEqual(trade["lead"], -0.30)
        self.assertAlmostEqual(trade["copy"], -0.06)


class AccountTests(unittest.TestCase):
    def test_slot_order_and_lockout(self):
        from research.score import one_slot

        def row(s, t):
            return dict(symbol=s, signal=t, end_ms=t + 1000)

        chosen = list(
            one_slot([row("B", 0), row("A", 0), row("C", 60999), row("D", 61000)])
        )
        self.assertEqual([r["symbol"] for r in chosen], ["A", "D"])

    def test_size_fixed_before_latency(self):
        t = np.array([0, 200, 700, 180400, 180900])
        p = np.array([1, 2, 2, 2, 2])
        r = execute(t, p, 0, 1, 1, 5, known_price=1)
        self.assertAlmostEqual(r["lead"], -0.60)
        self.assertAlmostEqual(r["copy"], -0.12)

    def test_calendar_includes_silent_days(self):
        from research.month_report import summary

        r = dict(
            date="2026-10-01",
            symbol="A",
            signal=0,
            end_ms=5,
            status="filled",
            lead="1",
            copy="0.2",
        )
        result = summary([r], ["2026-10-01", "2026-10-02"])
        self.assertEqual(result["lead"]["daily_ci"], [0.0, 2.0])
