"""Descriptive paired evidence only. No signal can access these files."""
import csv
from pathlib import Path
from statistics import median
from datetime import datetime, timezone
from zoneinfo import ZoneInfo


def read(name):
    with Path(__file__).with_name(name).open(encoding="utf8") as f:
        return list(csv.DictReader(f))


def report():
    pairs, contexts = read("matches.csv"), read("context.csv")
    assert len(pairs) == len(contexts) == 28
    keys = set()
    for p, c in zip(pairs, contexts):
        key = p["symbol"], p["display_time"]
        assert key not in keys and key == (c["symbol"], c["display_time"])
        keys.add(key)
        assert abs(int(p["x_minus_y_s"])) <= 5
        local = datetime.fromisoformat("2026-"+key[1]).replace(tzinfo=ZoneInfo("America/Los_Angeles"))
        utc = local.astimezone(timezone.utc).replace(second=0)
        assert utc == datetime.fromisoformat(c["utc_minute"])
    print("pairs, symbols, shorts:", len(keys), len({s for s, _ in keys}),
          sum(p["side"] == "S" for p in pairs))
    print("median hold seconds X/Y:", median(int(p["x_hold_s"]) for p in pairs),
          median(int(p["y_hold_s"]) for p in pairs))
    print("X exits sooner by duration:", sum(int(p["x_hold_s"]) < int(p["y_hold_s"]) for p in pairs))
    for side in ("S", "L"):
        cohort = [c for p, c in zip(pairs, contexts) if p["side"] == side]
        for field in ("prior_pct", "event_pct"):
            values = [float(c[field]) for c in cohort]
            print(side, field, "median %", round(median(values), 4),
                  ">=4%:", sum(v >= 4 for v in values), "/", len(values))
        print("event exceeds all previous 59:", sum(float(c["event_pct"]) >
              float(c["prior59_max_pct"]) for c in cohort))
        print("prior 59 bars >=4%:", sum(int(c["prior59_ge4"]) for c in cohort), "/", 59*len(cohort))


if __name__ == "__main__":
    report()
