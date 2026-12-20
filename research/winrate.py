"""Single pre-specified small take-profit check on frozen strength entries."""

from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from functools import partial
from research.exit_check import process, paths

OUT = Path("runs/small_tp")
MONTHS = ("06", "07", "10", "11")

if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    targets = [f for m in MONTHS for f in paths(m)]
    with ProcessPoolExecutor(4) as pool:
        list(
            pool.map(
                partial(process, output=OUT, policies=("small",)),
                sorted(targets, key=lambda f: -f.stat().st_size),
            )
        )
