"""Exit-only research, both alternatives evaluated on every strength candidate."""

import json
import subprocess
import tempfile
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
import numpy as np
from research.breakout import account, CACHE, paths
from research.funding_check import rates
from research.independent import RAW
from research.replay import market

OUT = Path("runs/exits")
POLICIES = ("lock", "extend")


def trigger(move, policy):
    if policy == "small":
        hits = np.flatnonzero((move <= -0.052) | (move >= 0.008))
        if not len(hits):
            return None, "timeout"
        k = hits[0]
        return k, "target" if move[k] >= 0.008 else "stop"
    peak = np.maximum.accumulate(move)
    if policy == "lock":
        # Approximate break-even for base-case fees and adverse exit slippage.
        hit = (move <= -0.052) | (move >= 0.104) | ((peak >= 0.052) & (move <= 0.002))
    elif policy == "extend":
        hit = (move <= -0.052) | ((peak >= 0.104) & (move <= peak - 0.052))
    else:
        raise ValueError(policy)
    idx = np.flatnonzero(hit)
    if not len(idx):
        return None, "timeout"
    k = idx[0]
    if policy == "lock" and move[k] >= 0.104:
        return k, "target"
    if peak[k] >= (0.052 if policy == "lock" else 0.104):
        return k, policy
    return k, "stop"


def replay(row, t, p, step, settlements, policy):
    delay, slip = (500, 0.001) if row["mode"] == "base" else (1000, 0.002)
    i = t.searchsorted(row["signal"] + 200)
    entry = p[i] * (1 + slip)
    deadline = t[i] + 1800000
    move = p[i : t.searchsorted(deadline, "right")] / entry - 1
    k, reason = trigger(move, policy)
    j = t.searchsorted((deadline if k is None else t[i + k]) + 200)
    lots = int(100 / p[t.searchsorted(row["signal"]) - 1] / step)
    out = dict(row, policy=policy, reason=reason, end_ms=int(t[j] + delay))
    out["lead_mtm"] = account(t, p, i, j, lots * step, slip, settlements)
    if row["status"] == "filled":
        a, b = t.searchsorted([t[i] + delay, t[j] + delay])
        out["end_ms"] = int(t[b])
        out["copy_mtm"] = account(t, p, a, b, (lots // 5) * step, slip, settlements)
    for key in ("lead", "copy"):
        m = out[key + "_mtm"]
        out[key] = m["net"] + m["charge"]
    return out


def process(f, output=OUT, policies=POLICIES):
    src = CACHE / (f.stem + ".json")
    dest = output / src.name
    rows = [r for r in json.loads(src.read_text()) if not r["early"]]
    if not rows:
        dest.write_text("[]")
        return
    symbol, date = f.stem.split("-aggTrades-")
    if date >= "2026-12-14":
        raise ValueError(f)
    with tempfile.TemporaryDirectory(dir="runs") as tmp:
        path = Path(tmp) / "raw"
        with path.open("wb") as out, subprocess.Popen(
            ["unzip", "-p", f], stdout=subprocess.PIPE
        ) as proc:
            subprocess.run(["runs/scan"], stdin=proc.stdout, stdout=out, check=True)
            if proc.wait():
                raise ValueError(f)
        data = np.memmap(path, dtype=RAW, mode="r")
        step = float(market(symbol).step)
        settlements = rates(symbol, date[:7])
        result = [
            replay(row, data["t"], data["p"], step, settlements, policy)
            for row in rows
            for policy in policies
        ]
        dest.write_text(json.dumps(result))
        print(f.name, flush=True)


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    targets = [f for m in ["06", "07", "10", "11"] for f in paths(m)]
    with ProcessPoolExecutor(4) as pool:
        list(pool.map(process, sorted(targets, key=lambda f: -f.stat().st_size)))
