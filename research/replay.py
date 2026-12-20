"""Reconstructed, offline single-symbol replay. Run as python -m research.replay."""
import argparse
from contextlib import nullcontext
from itertools import chain
import json
from collections import deque
from dataclasses import replace
from decimal import Decimal as D, ROUND_CEILING

from engine import Engine, Market, Order, Rules, Scanner, ZERO, ladder
from flashquant import archive


def market(symbol):
    coin = symbol.removesuffix('USDT')
    ticks = {name: D(tick) for tick, names in [
        ('.01', 'ETH ZEC'), ('.0001', 'BTW'), ('.0000001', 'AKE'),
        ('.00001', 'PORTAL AIN Q EDEN IRYS BREV 龙虾'),
        ('.000001', 'ZEREBRO ESPORTS US FIGHT')] for name in names.split()}
    step = D('.001') if coin in ('ETH', 'ZEC') else D('.1') if coin == 'PORTAL' else D(1)
    return Market(ticks[coin], step, D(20 if coin == 'ETH' else 5))


class Replay(Engine):
    def __init__(self, symbol, variant, emit):
        rules = Rules()
        if variant in ('V', 'M'):
            rules = replace(rules, slices=1)
        if variant == 'M':
            rules = replace(rules, maker=rules.taker)
        super().__init__({symbol: market(symbol)}, emit, rules)
        self.variant = variant
        self.m = self.markets[symbol]
        self.trigger = None
        self.high = ZERO

    def ready(self, x):
        return not self.active and not self.halt and x.t >= self.cool.get(x.s, 0)

    def begin(self, x, orders, stop, side=-1):
        self.active, self.side, self.start = x.s, side, x.t
        self.now, self.last[x.s] = x.t, x
        self.orders, self.stop = orders, stop
        self.first = self.exiting = self.pending = self.low = None
        self.before = self.lead.cash, self.copy.cash
        self.ratio = self.copy.cash / self.lead.cash
        self.cancel = x.t + self.r.ttl + self.r.latency
        self.live = False
        self.log('signal', side=side, stop=stop, levels=[(o.price, o.lots) for o in orders])
        if not orders and side == -1:
            self.finish('filters')

    def follow(self, x):
        ts, anchor = self.trigger
        if x.t <= ts:
            return
        r, m = self.r, self.m
        if self.variant == 'M':
            if x.t < ts + r.latency:
                return
            self.trigger = None
            px = x.price * (1+r.slip)
            size = int(self.lead.cash * D('.1') / px / m.step)
            if m.accepts(size, px):
                self.begin(x, [], px*(1-r.spacing), 1)
                self.first = x.t
                self.fill(self.lead, True, size, px, 'market')
                self.events.append((x.t+r.copy_delay, True, size, 0, px))
                self.mark(x)
            return
        if x.t >= ts + 30000:
            self.trigger = None
            return
        if x.price >= self.high:
            self.high, self.peak_time = x.price, x.t
        if (self.high < anchor*D('1.026') or x.t-self.peak_time < 2000
                or not anchor < x.price <= self.high*(1-r.spacing)):
            return

        def up(p):
            return (p/m.tick).to_integral_value(rounding=ROUND_CEILING)*m.tick

        self.trigger = None
        px, stop = up(self.high*(1-r.spacing/2)), up(self.high*(1+r.spacing/2))
        size = int(self.lead.cash * D('.1') / px / m.step)
        if m.accepts(size, px) and stop > px:
            self.anchor = anchor
            self.r = replace(r, target=1-anchor/px)
            self.begin(x, [Order(px, size)], stop)

    def advance(self, x, pressure):
        t, r, b = x.t, self.r, self.lead
        previous = self.last[x.s]
        self.now, self.last[x.s] = t, x
        if self.side < 0 and not self.live and t >= self.start+r.latency:
            self.live = True
            if previous.price >= self.orders[0].price:
                self.now = self.start+r.latency
                self.finish('crossed')
                return
        self.copy_due(x)
        if self.live and t < self.cancel and self.exiting is None:
            self.enter(x)
            if self.variant == 'V' and self.first is None and x.price <= self.anchor:
                self.cancel = min(self.cancel, t+r.latency)
        self.mark(x)
        if b.lots and self.pending and t >= self.pending[0]:
            self.exit(x, self.pending[1])
            self.pending = None
        if b.lots:
            why = None
            if (x.price-self.stop)*self.side <= 0:
                why = 'stop'
            elif self.halt:
                why = 'drawdown'
            elif self.side == 1:
                if t >= self.first+2000:
                    why = 'time'
            elif t-self.first >= r.timeout:
                why = 'timeout'
            elif self.exiting is not None:
                if t >= self.next_slice:
                    self.exit(x, 'slice')
            elif self.variant in ('T', 'U'):
                if self.low is None and x.price <= b.avg*(1-r.target):
                    self.low = x.price
                    self.cancel = min(self.cancel, t+r.latency)
                if self.low is not None:
                    self.low = min(self.low, x.price)
                    if x.price >= self.low*(1+r.target/2) or pressure:
                        why = 'protect'
                elif x.price >= b.avg*(1+r.spacing) and pressure:
                    why = 'adverse'
            elif x.price <= b.avg*(1-r.target):
                why = 'slice'
            if why and self.pending is None:
                self.pending = (t+r.latency, why)
                self.cancel = min(self.cancel, t+r.latency)
        self.mark(x)
        if not b.lots and not self.events and (self.first is not None or t >= self.cancel):
            self.finish('closed' if self.first is not None else 'expired')


def replay(trades, emit, end=None):
    """No new signals past end (exclusive UTC ms). Let existing cycles settle."""
    scan, early = Scanner(), Rules(shock=D('.02'))
    previous, books = None, {}
    flow, volume = deque(), [ZERO, ZERO]
    for x in trades:
        if not books:
            books = {v: Replay(x.s, v, lambda row, v=v: emit(dict(variant=v, **row)))
                     for v in 'RPTUMV'}
        if x.t >= 1797177600000 or min(x.qty, x.price) <= 0:
            raise ValueError('cutoff or invalid trade')
        if previous and (x.s != previous.s or x.t < previous.t or x.seq != previous.seq+1):
            raise ValueError('expected consecutive single-symbol trades')
        previous = x
        enabled = end is None or x.t < end
        if not enabled and not any(e.active or e.trigger for e in books.values()):
            break
        while flow and flow[0][0] <= x.t-2000:
            _, side, amount = flow.popleft()
            volume[side] -= amount
        amount = x.qty*x.price
        flow.append((x.t, x.buyer_maker, amount))
        volume[x.buyer_maker] += amount
        pressure = volume[0] > 2*volume[1]+D('.0001')
        hit = scan.update(x, early) == -1
        ref = scan.bars[0][1]*D('1.04')
        for v, e in books.items():
            e.count += 1
            if e.active:
                fresh = v == 'P' and e.first is None
                e.advance(x, pressure)
                if fresh and e.active and e.first is not None and enabled:
                    for child in (books['M'], books['V']):
                        if child.ready(x):
                            child.trigger = x.t, e.orders[0].price
                            child.high = ZERO
            elif e.ready(x):
                if v in ('M', 'V'):
                    if e.trigger:
                        e.follow(x)
                elif enabled and hit and (v in ('P', 'U') or x.price >= ref):
                    anchor = ref if v in ('P', 'U') else x.price
                    e.begin(x, *ladder(e.m, e.r, e.lead.cash, -1, anchor))
    if not books:
        raise ValueError('empty archive')
    return {v: dict(e.summary(), waiting_trigger=bool(e.trigger)) for v, e in books.items()}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('zip')
    parser.add_argument('--next-day')
    parser.add_argument('--events', help='new JSONL file for signals and fills')
    args = parser.parse_args()

    def stream():
        for filename in filter(None, (args.zip, args.next_day)):
            for trade, _ in archive(filename):
                yield trade

    ticks = stream()
    first = next(ticks)
    boundary = (first.t//86400000+1)*86400000
    with open(args.events, 'x') if args.events else nullcontext() as out:
        result = replay(chain([first], ticks),
                        lambda row: out and print(json.dumps(row, default=str), file=out), boundary)
    print(json.dumps(result, default=str, indent=2))
