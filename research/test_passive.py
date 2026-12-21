import unittest
from types import SimpleNamespace
import numpy as np
from research.passive import DT, fill, passive, book
from research.passive_report import schedule, windows


def tape(*rows):
    return np.array([(t, p, q, 0, s, 0) for t, p, q, s in rows], dtype=DT)


class PassiveTests(unittest.TestCase):
    def test_strict_price_side_and_capacity(self):
        x = tape(
            (0, 10, 100, 1), (1, 9, 100, 0), (2, 9, 4, 1), (3, 9, 7, 1), (4, 11, 20, 0)
        )
        self.assertEqual(fill(x, 0, 5, 1, 10, 1, 0.1), 3)
        self.assertIsNone(fill(x, 0, 5, 1, 10, 1, 0.01))
        self.assertEqual(fill(x, 0, 5, -1, 10, 1, 0.1), 4)
        self.assertIsNone(fill(x, 0, 4, -1, 10, 1, 0.1))

    def test_race_single_cycle(self):
        x = tape(
            (0, 10, 10, 1),
            (210, 9, 1000, 1),
            (390, 11, 1000, 0),
            (720, 10, 100, 0),
            (900, 10, 100, 1),
        )
        m = SimpleNamespace(step=0.01, tick=0.01, minimum=5)
        r = passive(x, "X", m, [], 0, 10, 1, "dual", "base")
        self.assertEqual(r["reason"], "race")
        self.assertGreater(r["lead_mtm"]["net"], 0)
        self.assertEqual(r["status"], "slip")
        self.assertEqual(r["copy_mtm"]["net"], 0)

    def test_crossed_on_activation(self):
        x = tape((0, 10, 10, 1), (199, 9, 1000, 1), (210, 9, 1000, 1))
        m = SimpleNamespace(step=0.01, tick=0.01, minimum=5)
        r = passive(x, "X", m, [], 0, 10, 1, "dip", "base")
        self.assertEqual(r["reason"], "unfilled")

    def test_miss_blocks_slot(self):
        def row(ts, reason):
            return dict(
                kind="dip", symbol="X", signal=ts, end_ms=ts + 15200, reason=reason
            )

        a, b, c, d = [
            row(t, "limit" if t else "unfilled") for t in (0, 15199, 15200, 40000)
        ]
        self.assertEqual(schedule([b, c, d, a], ("dip",)), ([c], 1))

    def test_short_fee_and_funding(self):
        r = book(
            np.array([10, 20]),
            np.array([100.0, 99.0]),
            0,
            1,
            1,
            -1,
            100,
            99,
            0.0002,
            0.0005,
            [(10, 0.5), (20, 0.001)],
        )
        self.assertAlmostEqual(r["net"], 1 - 0.02 - 0.0495 + 0.099)

    def test_no_window_across_gap(self):
        self.assertEqual(len(windows([], "copy")), 64)

    def test_copy_selection(self):
        from research.passive_report import copy_bridge

        def row(lead, copy, status):
            return dict(lead_mtm=dict(net=lead), copy_mtm=dict(net=copy), status=status)

        b = copy_bridge([row(5, 0, "slip"), row(5, -1, "filled"), row(-5, 2, "filled")])
        self.assertEqual(
            [b[k] for k in ("ideal", "miss_delta", "filled_delta", "actual")],
            [1, -1, 1, 1],
        )
        self.assertEqual(
            (b["missed_wins"], b["flipped_losses"], b["flipped_wins"]), (1, 1, 1)
        )
