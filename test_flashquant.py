from timing import measure
import tempfile
import unittest
import zipfile
from pathlib import Path
from dataclasses import replace
from decimal import Decimal as D

from engine import Engine, Rules, Market, Trade, ladder
from flashquant import demo, archive, universe

M = Market(D(".01"), D(".001"), D(5))
S = "DEMOUSDT"


class TestEngine(unittest.TestCase):
    def setUp(self):
        self.log = []
        self.e = Engine({S: M}, self.log.append)
        self.data = [t for t, _ in demo()]

    def drive(self, n):
        for t in self.data[:n]:
            self.e.on(t)

    def price(self, t, price, qty=100, maker=False):
        self.e.on(Trade(t, S, D(str(price)), D(str(qty)), maker, self.e.last[S].seq+1))

    def test_causal_timing(self):
        start = 30000
        for offset, expected in [(500, "same_second"), (1000, "after")]:
            tape = [(t, t.t) for t in self.data[:30]]
            tape.append((replace(self.data[30], t=start+offset), start+offset))
            self.assertEqual(measure(tape, start, start, -1),
                             [expected, offset, expected, offset])
            self.assertEqual(measure(tape, start, start+2000, -1)[0], "before")
        self.assertEqual(measure([], start, start, -1)[0], "missing")

    def test_missing_messages(self):
        with self.assertRaises(ValueError):
            measure([(self.data[i], 0) for i in (0, 2)], 30000, 30000, -1)

    def test_budget(self):
        for side in [-1, 1]:
            r = Rules()
            orders, stop = ladder(M, r, D(1000), side, D(100))
            self.assertEqual(len(orders), 4)
            worst = stop*(1-side*r.slip)
            loss = sum(o.lots*M.step*(abs(o.price-worst)+o.price*r.maker+worst*r.taker)
                       for o in orders)
            self.assertLessEqual(loss, D(5))
            self.assertLessEqual(sum(o.lots*M.step*o.price for o in orders), 600)

    def test_filters(self):
        self.assertEqual(ladder(M, Rules(), D(5), -1, D(100))[0], [])
        self.assertFalse(ladder(replace(M, tick=D(100)), Rules(), D(1000), -1, D(1))[0])

    def test_latency_touch_and_aggressor(self):
        self.drive(31)
        self.price(30001, 110)
        self.price(30200, self.e.orders[0].price)
        self.price(30201, 109, maker=True)
        self.assertEqual(self.e.lead.lots, 0)
        self.price(30202, 109, qty=1)
        self.assertEqual(self.e.lead.lots, 100)
        self.assertFalse(self.e.events)

    def test_partial_full_copy(self):
        self.drive(31)
        self.price(30200, 105.4, 1)
        self.price(30300, 105.5)
        self.assertEqual(len(self.e.events), 1)
        self.price(30799, 105.5)
        self.assertEqual(self.e.misses, 0)
        self.price(30800, 105.5)
        self.assertEqual(self.e.misses, 1)

    def test_copy_skips_worse_price(self):
        self.e = Engine({S: M}, self.log.append, Rules(copier=D(1000)))
        self.drive(32)
        self.price(30900, 104)
        self.assertEqual(self.e.misses, 1)
        self.assertEqual(self.e.copy.lots, 0)

    def test_expiry(self):
        self.drive(31)
        self.price(45000, 110)
        self.assertIsNone(self.e.active)
        self.assertEqual(self.log[-1]["reason"], "expired")

    def test_timeout_and_delay(self):
        self.drive(32)
        self.price(210300, 105.5)
        self.assertEqual(self.log[-1]["reason"], "timeout")
        self.assertEqual(self.e.summary()["pending"], 1)
        self.price(211000, 105.5)
        self.assertEqual(self.e.cycles, 1)

    def test_slicing_does_not_reopen(self):
        self.drive(32)
        self.price(31000, 102)
        left = self.e.lead.lots
        self.price(32000, 110)
        self.assertEqual(left, self.e.lead.lots)
        self.price(33000, 112)
        self.assertEqual(self.e.lead.lots, 0)
        self.assertEqual(self.log[-1]["reason"], "stop")

    def test_gap_halt(self):
        self.drive(32)
        self.price(31000, 180)
        self.assertTrue(self.e.halt)
        self.assertEqual(self.e.lead.lots, 0)
        self.assertEqual(self.log[-1]["price"], D("180.18"))
        self.price(32000, 180)
        self.assertFalse(self.e.copy.lots)

    def test_duplicate_and_gap(self):
        self.drive(1)
        self.e.on(self.data[0])
        self.assertEqual(self.e.count, 1)
        with self.assertRaises(ValueError):
            self.e.on(self.data[2])
        with self.assertRaises(ValueError):
            self.e.on(replace(self.data[0], price=D(99)))

    def test_reject_bad_price(self):
        for val in ["NaN", "Infinity", "-1", "0"]:
            with self.assertRaises(ValueError):
                self.e.on(replace(self.data[0], price=D(val)))

    def test_optional_long(self):
        self.e = Engine({S: M}, self.log.append, Rules(allow_long=True))
        self.drive(30)
        self.price(30000, 94, maker=True)
        self.price(30300, 93.6, maker=True)
        self.assertGreater(self.e.lead.lots, 0)
        self.price(31000, 80, maker=True)
        self.assertLess(self.e.lead.cash, 1000)

    def test_no_second_market(self):
        self.e = Engine({S: M, "B": M}, self.log.append)
        for x in self.data[:31]:
            self.e.on(x)
            self.e.on(replace(x, s="B"))
        self.assertEqual(self.e.active, S)
        self.assertEqual(len(self.log), 1)

    def test_roundtrip(self):
        self.drive(len(self.data))
        self.assertIsNone(self.e.active)
        self.assertEqual((self.e.cycles, self.e.wins, self.e.cwins), (2, 1, 1))
        self.assertGreater(self.e.lead.fees, 0)
        self.assertGreater(self.e.copy.fees, 0)
        self.assertLess(self.e.lead.cash, 995)
        self.assertEqual(self.e.copy.lots, 0)

    def test_exchange_info(self):
        info = dict(symbols=[dict(symbol=S, status="TRADING", contractType="PERPETUAL",
                                 quoteAsset="USDT", filters=[
                                     dict(filterType="PRICE_FILTER", tickSize="0.01"),
                                     dict(filterType="LOT_SIZE", stepSize="0.001", minQty="0"),
                                     dict(filterType="MIN_NOTIONAL", notional="5")])])
        self.assertEqual(universe(info), {S: M})

    def test_cutoff(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/(S+"-aggTrades-test.zip")
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("t.csv", "1,1,2,0,0,1797177599999,true\n2,1,2,0,0,1797177600000,false\n")
            source = archive(path)
            self.assertTrue(next(source)[0].buyer_maker)
            with self.assertRaises(ValueError):
                next(source)


if __name__ == "__main__":
    unittest.main()
