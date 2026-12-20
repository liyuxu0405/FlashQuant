import unittest
import numpy as np
from research.exit_check import trigger
from research.winrate_report import stats


class WinrateTests(unittest.TestCase):
    def test_first_touch(self):
        self.assertEqual(trigger(np.array([0.0, 0.008, -0.08]), "small"), (1, "target"))
        self.assertEqual(trigger(np.array([0.0, -0.052, 0.009]), "small"), (1, "stop"))
        self.assertEqual(trigger(np.array([0.0, 0.007]), "small"), (None, "timeout"))

    def test_copy_miss_is_not_a_loss(self):
        rows = [
            dict(
                start=i,
                symbol="S",
                date="d",
                reason="timeout",
                status=status,
                copy_mtm=dict(net=v, charge=0.0, high=max(v, 0.0), lows=[]),
            )
            for i, (v, status) in enumerate(
                [(0.0, "slip"), (1.0, "filled"), (-2.0, "filled")]
            )
        ]
        m = stats(rows, rows, "copy", ["d"])
        self.assertEqual(m["rate"], 50.0)
        self.assertEqual(m["loss_multiple"], 2.0)
