"""Four-month fixed reversal tests. No order routing or tunable grid."""

import json, tempfile, subprocess, sys
from functools import partial
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
import numpy as np
from research.independent import RAW
from research.breakout import paths
from research.replay import market
from research.funding_check import rates

OUT = Path("runs/reversal")
MONTHS = ("06", "07", "10", "11")


def signals(data):
    t, p = data["t"], data["p"]
    hits = np.flatnonzero(data["ref"])
    pos = 0
    while pos < len(hits):
        i = hits[pos]
        start = int(t[i])
        if start % 86400000 >= 84300000:
            break
        side = int(data["ref"][i])
        yield start, side, i, "direct"
        yield start, side, i, "ladder"
        end = t.searchsorted(start + 30000, "right")
        prices = p[i:end]
        extreme = (np.minimum.accumulate if side == 1 else np.maximum.accumulate)(
            prices
        )
        confirmed = np.flatnonzero((prices / extreme - 1) * side >= 0.01)
        if len(confirmed):
            yield start, side, i + confirmed[0], "confirm"
        pos = hits.searchsorted(t.searchsorted(start + 60000))


def mtm(t, p, fills, end, side, slip, settle):
    if not fills:
        return dict(net=0.0, high=0.0, lows=[], charge=0.0)
    a = fills[0][0]
    marks = np.zeros(end - a + 1)
    total = charge = 0.0
    for i, n, px, fee in fills:
        total += n
        marks[i - a :] += n * (side * (p[i : end + 1] - px) - px * fee)
        for ts, rate in settle:
            if t[i] < ts <= t[end]:
                cost = side * n * p[t.searchsorted(ts, "right") - 1] * rate
                marks[t.searchsorted(ts) - a :] -= cost
                charge += cost
    exit_px = p[end] * (1 - side * slip)
    net = marks[-1] - total * (slip * p[end] + 0.0005 * exit_px)
    curve = np.r_[0.0, marks, net]
    peaks = np.maximum.accumulate(curve)
    idx = np.r_[0, np.flatnonzero(np.diff(peaks) > 0) + 1]
    lows = np.minimum.reduceat(curve, idx)
    keep = lows < peaks[idx]
    return dict(
        net=float(net),
        charge=float(charge),
        high=float(peaks[-1]),
        lows=np.column_stack((peaks[idx][keep], lows[keep])).tolist(),
    )


def limit_fills(data, i, entry, side, step, tick, minimum, two=False):
    # Displayed levels use integer tick rounding. Require opposing prints through price.
    t, p = data["t"], data["p"]
    a = t.searchsorted(t[i] + 200)
    b = t.searchsorted(t[i] + 15200)
    cap = np.where(data["maker"][a:b] == (side == 1), data["qty"][a:b] * 0.1, 0.0)
    for offset in ((0.013,) if two else (0.013, 0.026)):
        px = (np.floor if side == 1 else np.ceil)(
            entry * (1 - side * offset) / tick
        ) * tick
        qty = int((100 / 3) / px / step) * step
        if qty * px < minimum or (p[a - 1] - px) * side <= 0:
            continue
        available = np.where((p[a:b] - px) * side < 0, cap, 0.0)
        cum = available.cumsum()
        k = cum.searchsorted(qty)
        if k == len(cum):
            continue
        cap[: k + 1] -= available[: k + 1]
        cap[k] += cum[k] - qty
        yield a + k, qty, px, 0.0002


def first_exit(p, a, b, side, avg, entry):
    while a < b:
        stop = min(a + 4096, b)
        prices = p[a:stop]
        hit = np.flatnonzero(
            ((prices / avg - 1) * side >= 0.008)
            | ((prices / entry - 1) * side <= -0.052)
        )
        if len(hit):
            return a + hit[0]
        a = stop
    return None


def simulate(
    data,
    symbol,
    m,
    settle,
    start,
    side,
    signal_idx,
    rule,
    mode,
    decision_ms=None,
    cost_log=None,
):
    t, p = data["t"], data["p"]
    delay, slip = (500, 0.001) if mode == "base" else (1000, 0.002)
    signal = int(t[signal_idx]) if decision_ms is None else decision_ms
    if decision_ms is not None and not (t[signal_idx] < signal <= t[signal_idx + 1]):
        raise ValueError("timer needs the last known print")
    i = t.searchsorted(signal + 200)
    step = float(m.step)
    budget = 100 / 3 if rule in ("ladder", "two") else 100
    qty = int(budget / p[signal_idx] / step) * step
    entry = p[i] * (1 + side * slip)
    if qty * entry < float(m.minimum):
        return None
    fills = [(i, qty, entry, 0.0005)]
    adds = (
        sorted(
            limit_fills(
                data,
                i,
                entry,
                side,
                step,
                float(m.tick),
                float(m.minimum),
                rule == "two",
            )
        )
        if rule in ("ladder", "two")
        else []
    )
    deadline = t[i] + 1800000
    b = t.searchsorted(deadline, "right")
    avg = entry
    while True:
        k = first_exit(p, fills[-1][0], adds[0][0] if adds else b, side, avg, entry)
        if k is not None or not adds:
            break
        fills.append(adds.pop(0))
        avg = sum(x[1] * x[2] for x in fills) / sum(x[1] for x in fills)
    trigger = deadline if k is None else t[k]
    reason = (
        "timeout"
        if k is None
        else ("stop" if (p[k] / entry - 1) * side <= -0.052 else "target")
    )
    j = t.searchsorted(trigger + 200)
    # Pending add orders may still execute during cancellation latency.
    fills.extend(x for x in adds if t[x[0]] < trigger + 200)
    copied = []
    for idx, n, px, _ in fills:
        ci = t.searchsorted(t[idx] + delay)
        ce = p[ci] * (1 + side * slip)
        size = (round(n / step) // 5) * step
        if size * ce >= float(m.minimum) and (ce / px - 1) * side <= 0.003:
            copied.append((ci, size, ce, 0.0005))
    cj = t.searchsorted(t[j] + delay)
    if cost_log is not None:
        for account, legs, end in (("lead", fills, j), ("copy", copied, cj)):
            exit_px = p[end] * (1 - side * slip)
            fee = sum(n * (px * rate + exit_px * 0.0005) for _, n, px, rate in legs)
            impact = sum(
                n * slip * (p[end] + (p[a] if rate == 0.0005 else 0))
                for a, n, px, rate in legs
            )
            gross = sum(
                n * side * (p[end] - (p[a] if rate == 0.0005 else px))
                for a, n, px, rate in legs
            )
            cost_log[account] = dict(
                gross=float(gross), fee=float(fee), slippage=float(impact)
            )
    return dict(
        symbol=symbol,
        date=str(np.datetime64(start, "ms").astype("datetime64[D]")),
        mode=mode,
        rule=rule,
        start=start,
        signal=signal,
        entry_ms=int(t[i]),
        end_ms=int(t[cj]),
        side=side,
        reason=reason,
        levels=len(fills),
        copies=len(copied),
        status="filled" if copied else "miss",
        lead_mtm=mtm(t, p, fills, j, side, slip, settle),
        copy_mtm=mtm(t, p, copied, cj, side, slip, settle),
    )


def process(f, two=False):
    symbol, date = f.stem.split("-aggTrades-")
    if date >= "2026-12-14":
        raise ValueError(f)
    dest = (Path("runs/two_level") if two else OUT) / (f.stem + ".json")
    if two:
        reference = [
            r
            for r in json.loads((OUT / dest.name).read_text())
            if r["side"] == 1 and r["rule"] == "ladder"
        ]
        if not reference:
            dest.write_text("[]")
            return
    with tempfile.TemporaryDirectory(dir="runs") as tmp:
        path = Path(tmp) / "raw"
        with path.open("wb") as out, subprocess.Popen(
            ["unzip", "-p", f], stdout=subprocess.PIPE
        ) as proc:
            subprocess.run(["runs/revscan"], stdin=proc.stdout, stdout=out, check=True)
            if proc.wait():
                raise ValueError(f)
        result = []
        if path.stat().st_size:
            data = np.memmap(path, dtype=RAW, mode="r")
            day = int(np.datetime64(date, "D").astype(int)) * 86400000
            if data["t"][0] < day or data["t"][-1] >= day + 86400000:
                raise ValueError(f)
            settle = [
                x for x in rates(symbol, date[:7]) if day <= x[0] < day + 86400000
            ]
            if not settle:
                raise ValueError(date)
            m = market(symbol)
            for args in signals(data):
                if two:
                    if args[1] != 1 or args[3] != "ladder":
                        continue
                    args = (*args[:3], "two")
                for mode in ("base", "stress"):
                    row = simulate(data, symbol, m, settle, *args, mode)
                    if row:
                        result.append(row)
        if two:
            if [(r["signal"], r["mode"]) for r in result] != [
                (r["signal"], r["mode"]) for r in reference
            ] or any(r["levels"] > 2 for r in result):
                raise ValueError(f)
        dest.write_text(json.dumps(result))
        print(f.name, len(result), flush=True)


if __name__ == "__main__":
    two = "--two" in sys.argv
    (Path("runs/two_level") if two else OUT).mkdir(exist_ok=True)
    targets = [f for month in MONTHS for f in paths(month)]
    with ProcessPoolExecutor(4) as pool:
        list(
            pool.map(
                partial(process, two=two),
                sorted(targets, key=lambda f: -f.stat().st_size),
            )
        )
