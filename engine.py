"""Public trades only. All quantities inside Book are integer lots."""
from collections import deque
from dataclasses import dataclass
from decimal import Decimal as D, ROUND_CEILING, ROUND_FLOOR
from typing import Callable

ZERO = D(0)


@dataclass(frozen=True)
class Market:
    tick: D
    step: D
    minimum: D
    min_qty: D = ZERO

    def __post_init__(self):
        if not all(x.is_finite() and x >= 0 for x in vars(self).values()) or min(self.tick, self.step) <= 0:
            raise ValueError("invalid contract filters")

    def accepts(self, lots, price):
        q = lots * self.step
        return lots > 0 and q >= self.min_qty and q * price >= self.minimum


@dataclass(frozen=True)
class Rules:
    capital: D = D("1000")
    copier: D = D("200")
    risk: D = D(".005")
    notional: D = D(".6")
    drawdown: D = D(".03")
    shock: D = D(".04")
    min_flow: D = D("50000")
    offset: D = D(".002")
    spacing: D = D(".013")
    levels: int = 4
    beyond: D = D(".02")
    target: D = D(".012")
    maker: D = D(".0002")
    taker: D = D(".0005")
    slip: D = D(".001")
    copy_limit: D = D(".003")
    participation: D = D(".1")
    window: int = 30000
    latency: int = 200
    copy_delay: int = 500
    ttl: int = 15000
    timeout: int = 180000
    cooldown: int = 60000
    slice_ms: int = 2500
    slices: int = 10
    allow_long: bool = False

    def __post_init__(self):
        for k, v in vars(self).items():
            if isinstance(v, D) and (not v.is_finite() or v <= 0):
                raise ValueError(k)
            if type(v) is int and v <= 0:
                raise ValueError(k)
        if (self.levels > 16 or self.latency >= self.ttl or self.ttl >= self.timeout
                or max(self.risk, self.drawdown, self.slip, self.target, self.shock) >= 1
                or self.notional > 1 or self.participation > 1):
            raise ValueError("unsafe simulation settings")


@dataclass(frozen=True)
class Trade:
    t: int  # observation time in milliseconds
    s: str
    price: D
    qty: D
    buyer_maker: bool
    seq: int


@dataclass
class Order:
    price: D
    lots: int
    filled: int = 0


def ladder(m, r, equity, side, anchor):
    """side -1 sells the spike, +1 buys a flush. Reserve for every level."""
    def tick(p):
        rounding = ROUND_CEILING if side < 0 else ROUND_FLOOR
        return (p / m.tick).to_integral_value(rounding=rounding) * m.tick

    first = tick(anchor * (1 - side * r.offset))
    px = [tick(first * (1 - side * i * r.spacing)) for i in range(r.levels)]
    stop = tick(px[-1] * (1 - side * r.beyond))
    if min(px + [stop]) <= 0 or len(set(px + [stop])) != len(px) + 1:
        return [], stop
    weights = [1 + min(i, 6) * D(".25") for i in range(len(px))]
    worst = stop * (1 - side * r.slip)
    loss = sum(w * (abs(p - worst) + p*r.maker + worst*r.taker)
               for p, w in zip(px, weights))
    base = min(equity*r.risk / loss, equity*r.notional / sum(
        p*w for p, w in zip(px, weights)))
    orders = [Order(p, int(base*w/m.step)) for p, w in zip(px, weights)]
    if not all(m.accepts(o.lots, o.price) for o in orders):
        return [], stop
    return orders, stop


class Book:
    def __init__(self, capital):
        self.cash = self.peak = capital
        self.dd = self.fees = self.avg = ZERO
        self.lots = 0

    def fill(self, opening, n, px, rate, side, step):
        if n <= 0 or (not opening and n > self.lots):
            raise ValueError("invalid fill")
        fee = n * step * px * rate
        self.fees += fee
        self.cash -= fee
        if opening:
            self.avg = (self.avg*self.lots + px*n) / (self.lots+n)
            self.lots += n
        else:
            self.cash += (px-self.avg)*side*n*step
            self.lots -= n
            if not self.lots:
                self.avg = ZERO

    def mark(self, p, side, step):
        equity = self.cash + self.lots*step*side*(p-self.avg)
        self.peak = max(self.peak, equity)
        self.dd = max(self.dd, 1-equity/self.peak)
        return equity


class Scanner:
    """One-second buckets, prior completed buckets plus observed trades only."""
    def __init__(self):
        self.bars = deque()
        self.flow = ZERO

    def update(self, x, r):
        sec = x.t // 1000
        b = self.bars
        while b and (sec-b[0][0])*1000 > r.window:
            self.flow -= b.popleft()[2]
        if not b or b[-1][0] != sec:
            b.append([sec, x.price, ZERO])
        b[-1][1] = x.price
        b[-1][2] += x.qty*x.price
        self.flow += x.qty*x.price
        if (sec-b[0][0])*1000 < r.window or self.flow < r.min_flow or len(b) < 10:
            return 0
        move = x.price/b[0][1]-1
        if move >= r.shock:
            return -1
        return int(r.allow_long and move <= -r.shock)


class Engine:
    """One global reservation including outstanding copier executions."""
    def __init__(self, markets, emit: Callable, rules=Rules()):
        self.markets, self.emit, self.r = markets, emit, rules
        self.lead, self.copy = Book(rules.capital), Book(rules.copier)
        self.scans, self.last, self.cool = {}, {}, {}
        self.active = None
        self.halt = False
        self.now = -1
        self.count = self.cycles = self.misses = self.wins = self.cwins = 0
        self.events = deque()

    def log(self, event, **data):
        self.emit(dict(t=self.now, symbol=self.active, event=event, **data))

    def on(self, x):
        if (type(x.t) is not int or x.t < 0 or type(x.seq) is not int or x.seq < 0
                or type(x.buyer_maker) is not bool or x.s not in self.markets
                or not all(p.is_finite() and p > 0 for p in (x.price, x.qty))):
            raise ValueError("invalid trade")
        prev = self.last.get(x.s)
        if prev == x:
            return
        if x.t < self.now or (prev and x.seq <= prev.seq):
            raise ValueError("out of order or conflicting print")
        if prev and x.seq != prev.seq+1:
            raise ValueError(f"missing aggTrade on {x.s}")
        self.last[x.s] = x
        self.now = x.t
        self.count += 1
        if x.s not in self.scans:
            self.scans[x.s] = Scanner()
        side = self.scans[x.s].update(x, self.r)
        if self.active:
            if self.active == x.s:
                self.manage(x)
            return
        if not side or self.halt or x.t < self.cool.get(x.s, 0):
            return
        self.active, self.side, self.m = x.s, side, self.markets[x.s]
        self.orders, self.stop = ladder(self.m, self.r, self.lead.cash, side, x.price)
        self.start = self.now
        self.first = self.exiting = None
        self.before = self.lead.cash, self.copy.cash
        self.ratio = self.copy.cash/self.lead.cash
        self.log("signal", side=side, anchor=x.price, flow=self.scans[x.s].flow,
                 stop=self.stop, levels=[(o.price, o.lots) for o in self.orders])
        if not self.orders:
            self.finish("filters")

    def fill(self, book, opening, n, price, why):
        lead = book is self.lead
        rate = self.r.maker if lead and opening else self.r.taker
        book.fill(opening, n, price, rate, self.side, self.m.step)
        self.log("fill", account="lead" if lead else "copy", opening=opening,
                 qty=n*self.m.step, price=price, reason=why, lots_left=book.lots,
                 cash=book.cash)

    def copy_due(self, x):
        while self.events and self.events[0][0] <= x.t:
            _, opening, n, total, ref = self.events.popleft()
            px = x.price*(1+self.r.slip*self.side*(1 if opening else -1))
            if opening:
                size = int(n*self.ratio)
                if (not self.m.accepts(size, px) or (px/ref-1)*self.side > self.r.copy_limit
                        or (self.copy.lots+size)*self.m.step*px > self.copy.cash*self.r.notional):
                    self.misses += 1
                    self.log("copy_miss", ref=ref, price=px, requested=size)
                    continue
            else:
                size = self.copy.lots*n//total
            if size:
                self.fill(self.copy, opening, size, px, "delayed")

    def enter(self, x):
        # Require penetration and the opposite aggressor. No reuse of print size.
        if x.buyer_maker != (self.side == 1):
            return
        capacity = int(x.qty*self.r.participation/self.m.step)
        for o in self.orders:
            if not capacity or (x.price-o.price)*self.side >= 0:
                break
            n = min(capacity, o.lots-o.filled)
            if n:
                self.fill(self.lead, True, n, o.price, "ladder")
                o.filled += n
                capacity -= n
                if self.first is None:
                    self.first = x.t
                if o.filled == o.lots:
                    self.events.append((x.t+self.r.copy_delay, True, o.lots, 0, o.price))

    def exit(self, x, why):
        if self.exiting is None:
            self.exiting = x.t
            self.chunk = max(1, self.lead.lots//self.r.slices)
            self.next_slice = x.t
            self.orders.clear()
        full = why != "slice"
        if not full and x.t < self.next_slice:
            return
        total = self.lead.lots
        n = total if full else min(total, self.chunk)
        px = x.price*(1-self.side*self.r.slip)
        self.fill(self.lead, False, n, px, why)
        self.events.append((x.t+self.r.copy_delay, False, n, total, px))
        self.next_slice = x.t+self.r.slice_ms

    def mark(self, x):
        for b in (self.lead, self.copy):
            b.mark(x.price, self.side, self.m.step)
            if b.dd >= self.r.drawdown and not self.halt:
                self.halt = True
                self.log("halt", reason="drawdown")

    def manage(self, x):
        r, side = self.r, self.side
        self.copy_due(x)
        if self.exiting is None and r.latency <= x.t-self.start < r.ttl:
            self.enter(x)
        self.mark(x)
        if self.lead.lots:
            if (x.price-self.stop)*side <= 0:
                self.exit(x, "stop")
            elif self.halt:
                self.exit(x, "drawdown")
            elif x.t-self.first >= r.timeout:
                self.exit(x, "timeout")
            elif self.exiting is not None or (x.price/self.lead.avg-1)*side >= r.target:
                self.exit(x, "slice")
            self.mark(x)
        if not self.lead.lots and not self.events and (self.first is not None or x.t-self.start >= r.ttl):
            self.finish("closed" if self.first is not None else "expired")

    def finish(self, reason):
        if self.copy.lots or self.lead.lots or self.events:
            raise RuntimeError("unresolved inventory")
        a, b = self.lead.cash-self.before[0], self.copy.cash-self.before[1]
        if self.first is not None:
            self.cycles += 1
            self.wins += a > 0
            self.cwins += b > 0
        self.log("end", reason=reason, lead_net=a, copy_net=b)
        self.cool[self.active] = self.now+self.r.cooldown
        self.active = None

    def summary(self):
        result = dict(prints=self.count, closed=self.cycles, active=self.active,
                      halted=self.halt, pending=len(self.events), missed_levels=self.misses)
        for k, book, start, wins in (("lead", self.lead, self.r.capital, self.wins),
                                     ("copy", self.copy, self.r.copier, self.cwins)):
            mtm = book.cash
            if self.active:
                mtm = book.mark(self.last[self.active].price, self.side, self.m.step)
            result[k] = dict(net_mtm=mtm-start, fees=book.fees, wins=wins,
                             drawdown=book.dd, open_lots=book.lots)
        return result
