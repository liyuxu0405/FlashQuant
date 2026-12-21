"""Trade-driven passive orders. Single flat-to-flat cycle, no trading interface."""

import json
from pathlib import Path
import tempfile, subprocess, sys
from concurrent.futures import ProcessPoolExecutor
import numpy as np
from research.replay import market
from research.independent import RAW, signals
from research.breakout import simulate, filters
from research.funding_check import rates
from research.passive_data import ROOT

OUT = Path("runs/passive_out")
DT = RAW + [("shock", "=i8")]
ZERO = dict(net=0.0, charge=0.0, high=0.0, lows=[])


def rounded(p, tick, side):
    return float((np.floor if side == 1 else np.ceil)(p / tick) * tick)


def fill(data, begin, end, side, price, qty, part):
    """Full fill proxy only after through-price volume; skip incomplete orders."""
    if begin >= end:
        return None
    sl = data[begin:end]
    eligible = ((sl["p"] - price) * side < 0) & (sl["maker"] == (side == 1))
    ids = np.flatnonzero(eligible)
    if not len(ids):
        return None
    k = (sl["qty"][ids] * part).cumsum().searchsorted(qty)
    return None if k == len(ids) else int(begin + ids[k])


def book(t, p, i, j, n, side, entry, exit_price, entry_fee, exit_fee, settle):
    x = n * (side * (p[i : j + 1] - entry) - entry * entry_fee)
    charge = 0.0
    for ms, rate in settle:
        if t[i] < ms <= t[j]:
            cost = side * n * rate * p[t.searchsorted(ms, "right") - 1]
            x[t.searchsorted(ms) - i :] -= cost
            charge += cost
    net = (
        n * (side * (exit_price - entry) - entry * entry_fee - exit_price * exit_fee)
        - charge
    )
    curve = np.r_[0.0, x, net]
    peaks = np.maximum.accumulate(curve)
    ix = np.r_[0, np.flatnonzero(np.diff(peaks) > 0) + 1]
    troughs = np.minimum.reduceat(curve, ix)
    use = troughs < peaks[ix]
    return dict(
        net=float(net),
        charge=float(charge),
        high=float(peaks[-1]),
        lows=np.column_stack((peaks[ix][use], troughs[use])).tolist(),
    )


def passive(data, symbol, m, settle, ts, ref, side, kind, mode):
    t, p = data["t"], data["p"]
    delay, slip, part = (500, 0.001, 0.10) if mode == "base" else (1000, 0.002, 0.01)
    step, tick = float(m.step), float(m.tick)
    trend = kind == "pullback"
    spread = 0.002 if trend else 0.013
    a, b = t.searchsorted([ts + 200, ts + 15200])
    levels = [
        (s, rounded(ref * (1 - s * spread), tick, s))
        for s in ((1, -1) if kind == "dual" else (side,))
    ]
    # Both quotes share the same lot size, so an opposite race fill flattens.
    lots = int(100 / max(x[1] for x in levels) / step)
    qty = lots * step
    orders = []
    for s, px in levels:
        if qty * px < float(m.minimum) or (p[a - 1] - px) * s <= 0:
            continue
        k = fill(data, a, b, s, px, qty, part)
        if k is not None:
            orders.append((k, s, px))
    result = dict(
        symbol=symbol,
        date=str(np.datetime64(ts, "ms").astype("datetime64[D]")),
        signal=ts,
        start=ts,
        mode=mode,
        kind=kind,
        end_ms=ts + 15200,
        reason="unfilled",
    )
    if not orders:
        return result
    orders.sort()
    i, side, entry = orders[0]
    ready = t.searchsorted(t[i] + 200)
    deadline = t[i] + 1800000
    end = t.searchsorted(deadline, "right")
    target = rounded(entry * (1 + side * (0.104 if trend else 0.008)), tick, -side)
    race = len(orders) == 2 and orders[1][0] < ready
    if race:
        j, _, exit_price = orders[1]
        reason = "race"
        fee = 0.0002
    else:
        # On the initial activation check a marketable take profit falls back to taker.
        stop_hits = np.flatnonzero((p[i:end] / entry - 1) * side <= -0.052)
        trigger = t[i + stop_hits[0]] if len(stop_hits) else deadline
        reason = "stop" if len(stop_hits) else "timeout"
        if trigger >= t[i] + 200 and (p[ready - 1] - target) * side >= 0:
            trigger = t[i] + 200
            reason = "marketable"
        cancel = t.searchsorted(trigger + 200)
        close = (
            None
            if reason == "marketable" or trigger < t[i] + 200
            else fill(data, ready, cancel, -side, target, qty, part)
        )
        if close is not None:
            j, exit_price, reason, fee = close, target, "limit", 0.0002
        else:
            j = cancel
            exit_price = p[j] * (1 - side * slip)
            fee = 0.0005
    lead = book(t, p, i, j, qty, side, entry, exit_price, 0.0002, fee, settle)
    ci = t.searchsorted(t[i] + delay)
    ce = p[ci] * (1 + side * slip)
    size = (lots // 5) * step
    copied = ZERO
    status = "filled"
    done = int(t[j] + delay)
    if size * ce < float(m.minimum):
        status = "minimum"
    elif (ce / entry - 1) * side > 0.003:
        status = "slip"
    else:
        cj = t.searchsorted(done)
        done = int(t[cj])
        copied = book(
            t,
            p,
            ci,
            cj,
            size,
            side,
            ce,
            p[cj] * (1 - side * slip),
            0.0005,
            0.0005,
            settle,
        )
    result.update(
        entry_ms=int(t[i]),
        end_ms=done,
        exit_ms=int(t[j]),
        side=side,
        reason=reason,
        status=status,
        lead_mtm=lead,
        copy_mtm=copied,
    )
    return result


def process(f):
    sym, date = f.stem.split("-aggTrades-")
    if date >= "2026-12-14":
        raise ValueError(f)
    dest = OUT / (f.stem + ".json")
    if dest.exists():
        return
    with tempfile.TemporaryDirectory(dir="runs") as tmp:
        raw = Path(tmp) / "raw"
        with raw.open("wb") as out, subprocess.Popen(
            ["unzip", "-p", f], stdout=subprocess.PIPE
        ) as proc:
            subprocess.run(
                ["runs/passive_scan"], stdin=proc.stdout, stdout=out, check=True
            )
            if proc.wait():
                raise ValueError(f)
        data = np.memmap(raw, dtype=DT, mode="r")
        t, p = data["t"], data["p"]
        day = int(np.datetime64(date, "D").astype(int)) * 86400000
        if t[0] < day or t[-1] >= day + 86400000:
            raise ValueError(f)
        settle = [x for x in rates(sym, date[:7]) if day <= x[0] < day + 86400000]
        if not settle:
            raise ValueError(f)
        m = market(sym)
        rows = []
        for start in signals(data, sym):
            if start - day >= 84300000:
                continue
            setup = filters(t, p, data["qty"], start)
            if not setup:
                continue
            for mode in ("base", "stress"):
                trade = simulate(t, p, start, setup, m, settle, mode, False)
                rows.append(
                    dict(
                        kind="trend",
                        symbol=sym,
                        date=date,
                        mode=mode,
                        signal=start + 180001,
                        start=start,
                        side=1,
                        **trade
                    )
                )
                rows.append(
                    passive(
                        data,
                        sym,
                        m,
                        settle,
                        start + 180001,
                        setup[0],
                        1,
                        "pullback",
                        mode,
                    )
                )
        hits = np.flatnonzero(data["shock"])
        pos = 0
        while pos < len(hits):
            i = hits[pos]
            ts = int(t[i])
            if ts - day >= 84300000:
                break
            side = int(data["shock"][i])
            for mode in ("base", "stress"):
                for kind in (["dip", "dual"] if side == 1 else ["dual"]):
                    rows.append(
                        passive(data, sym, m, settle, ts, p[i], side, kind, mode)
                    )
            pos = hits.searchsorted(t.searchsorted(ts + 60000))
        dest.with_suffix(".tmp").write_text(json.dumps(rows))
        dest.with_suffix(".tmp").rename(dest)
        print(f.name, len(rows), flush=True)


def files():
    return [
        Path(x)
        for name in ("files", "extra")
        for x in (ROOT / (name + ".txt")).read_text().splitlines()
    ]


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    targets = files()
    if "--available" in sys.argv:
        targets = [f for f in targets if f.exists()]
    if not all(f.exists() for f in targets):
        raise ValueError("archives missing")
    with ProcessPoolExecutor(4) as pool:
        list(pool.map(process, sorted(targets, key=lambda f: -f.stat().st_size)))
