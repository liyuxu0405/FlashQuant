"""One UTC day, offline. Uses only raw aggTrades, no study workbooks."""

import argparse
from pathlib import Path
import json
from tempfile import TemporaryDirectory
from research import regime
from research.score import one_slot, score


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archives", nargs="+", type=Path)
    parser.add_argument(
        "--variant", choices=("strength", "aligned"), default="strength"
    )
    parser.add_argument("--stress", action="store_true")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    if not Path("runs/scan").is_file():
        parser.error("compile research/scan.cpp to runs/scan first")
    if len({path.stem.split("-aggTrades-")[-1] for path in args.archives}) != 1:
        parser.error("supply a single UTC date")
    if len({path.stem for path in args.archives}) != len(args.archives):
        parser.error("duplicate archive name")
    rows = []
    with TemporaryDirectory(dir="runs") as tmp:
        for path in args.archives:
            cache = Path(tmp) / (path.stem + ".json")
            regime.process(path, output=cache, raw_only=True)
            rows.extend(json.loads(cache.read_text())["rows"])
    mode = "stress" if args.stress else "base"
    orders = list(
        one_slot(r for r in rows if r["variant"] == args.variant and r["mode"] == mode)
    )
    result = dict(mode=mode, variant=args.variant, orders=orders)
    if orders:
        metrics = score(orders)
        for account in ("lead", "copy"):
            metrics[account] = {
                k: metrics[account][k] for k in ("net", "wins", "closed_dd_pct")
            }
        result["metrics"] = metrics
    with args.out.open("x") as out:
        json.dump(result, out, indent=2)
        out.write("\n")


if __name__ == "__main__":
    main()
