import unittest
from decimal import Decimal as D

from engine import Trade
from research.replay import replay


def ticks(points):
    for seq, (t, p) in enumerate(points):
        yield Trade(t, 'AINUSDT', D(str(p)), D(100000), False, seq)


class ResearchTests(unittest.TestCase):
    warmup = [(t*1000, 1) for t in range(30)] + [(30000, 1.02)]

    def test_retest_and_copier(self):
        rows = []
        path = self.warmup + [(30200, 1.043), (30400, 1.08), (32399, 1.06),
                              (32400, 1.06), (32600, 1.074), (33100, 1.074),
                              (34000, 1.04), (34200, 1.04), (34700, 1.04)]
        result = replay(ticks(path), rows.append)
        events = [(r['event'], r['t']) for r in rows if r['variant']=='V']
        self.assertEqual(events, [('signal', 32400), ('fill', 32600), ('fill', 33100),
                                  ('fill', 34200), ('fill', 34700), ('end', 34700)])
        for v in 'MV':
            self.assertEqual(result[v]['closed'], 1)
            self.assertIsNone(result[v]['active'])

    def test_crossed(self):
        rows = []
        replay(ticks(self.warmup+[(30199, 1.05), (30200, 1.06)]), rows.append)
        self.assertTrue(any(r['variant']=='P' and r.get('reason')=='crossed' for r in rows))
        self.assertFalse(any(r['variant'] in 'MV' for r in rows))

    def test_gap_and_cutoff(self):
        for path in (list(ticks([(1, 1), (2, 1), (3, 1)]))[::2],
                     ticks([(1797177600000, 1)])):
            with self.assertRaises(ValueError):
                replay(path, lambda row: None)
