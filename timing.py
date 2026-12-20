"""Compare observed print crossings against public opening seconds, never trade."""
import csv
import sys
from datetime import datetime, timezone
from pathlib import Path
from decimal import Decimal as D
from flashquant import archive
from engine import Rules, Scanner
from study import read


def measure(rows, start, opening, side):
    scanner, rules = Scanner(), Rules(allow_long=True)
    prev = baseline = first = signal = last = None
    for trade, _ in rows:
        if trade.t < start-60000:
            continue
        if trade.t >= start+60000:
            break
        if prev and (trade.t < prev.t or trade.seq != prev.seq+1):
            raise ValueError("incomplete or unordered aggTrades")
        prev = trade
        direction = scanner.update(trade, rules)
        if trade.t < start:
            baseline = trade.price
            continue
        last = trade.t
        if baseline is not None and first is None and (1-trade.price/baseline)*side >= D(".04"):
            first = trade.t
        if signal is None and direction == side:
            signal = trade.t

    def classify(t):
        if baseline is None or last is None:
            return "missing"
        if t is None:
            return "no_cross_observed"
        if t < opening:
            return "before"
        if t < opening+1000:
            return "same_second"
        return "after"

    return [classify(first), None if first is None else first-opening,
            classify(signal), None if signal is None else signal-opening]


def main(folder):
    out = csv.writer(sys.stdout)
    out.writerow(["symbol", "y_display", "cross", "cross_ms", "scanner", "scanner_ms"])
    for p, c in zip(read("matches.csv"), read("context.csv"), strict=True):
        dt = datetime.fromisoformat(c["utc_minute"]).astimezone(timezone.utc)
        start = int(dt.timestamp()*1000)
        opening = start+int(p["display_time"][-2:])*1000
        filename = f'{p["symbol"]}USDT-aggTrades-{dt.date()}.zip'
        prefix = [p["symbol"], p["display_time"]]
        if not (folder/filename).exists() or dt.hour == dt.minute == 0:
            out.writerow(prefix+["missing", "", "missing", ""])
            continue
        values = measure(archive(folder/filename), start, opening, -1 if p["side"] == "S" else 1)
        out.writerow(prefix+values)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
