"""Fetch an earlier month without looking at prior P trigger times."""

from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from research import extra_data as source


def main():
    source.MONTH = "2026-06"
    source.START, source.END = 1780272000000, 1782864000000
    source.DIR = Path("runs/june")
    source.DIR.mkdir(exist_ok=True)
    symbols = sorted({f.name.split("-")[0] for f in Path("runs/opt").glob("*.events")})
    if len(symbols) != 14:
        raise ValueError(symbols)
    paths = []
    with ThreadPoolExecutor(8) as pool:
        for result in as_completed(
            [
                pool.submit(
                    source.candidates, s, 1780582500000 if s == "BTWUSDT" else None
                )
                for s in symbols
            ]
        ):
            symbol, days = result.result()
            print(symbol, len(days), flush=True)
            paths.extend(
                source.DIR / f"{symbol}-aggTrades-{d}.zip" for d in sorted(days)
            )
        paths.sort()
        (source.DIR / "manifest.txt").write_text("".join(str(f) + "\n" for f in paths))
        list(pool.map(source.download, paths))
        if not all(path.exists() for path in paths):
            raise ValueError("missing June data")


if __name__ == "__main__":
    main()
