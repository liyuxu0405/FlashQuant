"""FlashQuant: public USD-M trades -> deterministic paper ledger. No trading keys."""
import argparse
import csv
import heapq
import io
import json
import time
import zipfile
from dataclasses import asdict
from decimal import Decimal as D
from pathlib import Path
from urllib.request import urlopen

from engine import Engine, Market, Rules, Trade


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, default=str, allow_nan=False)


def universe(info):
    result = {}
    for item in info["symbols"]:
        if (item["contractType"], item["status"], item["quoteAsset"]) != (
                "PERPETUAL", "TRADING", "USDT"):
            continue
        f = {row["filterType"]: row for row in item["filters"]}
        lot = f["LOT_SIZE"]
        result[item["symbol"]] = Market(D(f["PRICE_FILTER"]["tickSize"]),
                                        D(lot["stepSize"]), D(f["MIN_NOTIONAL"]["notional"]),
                                        D(lot["minQty"]))
    return result


def live(markets):
    from websockets.sync.client import connect
    if not 0 < len(markets) <= 1024:
        raise ValueError("select 1..1024 contracts")
    streams = [s.lower()+"@aggTrade" for s in markets]
    with connect("wss://fstream.binance.com/market/ws", open_timeout=12) as ws:
        ws.send(encode(dict(method="SUBSCRIBE", params=streams, id=1)))
        acknowledged = False
        while True:
            msg = json.loads(ws.recv(timeout=30))
            now = time.time_ns()//1000000
            if msg.get("id") == 1 and "result" in msg and msg["result"] is None:
                acknowledged = True
                continue
            if msg.get("e") != "aggTrade":
                raise ValueError(str(msg)[:250])
            if not acknowledged:
                continue
            if not -1000 <= now-msg["T"] <= 3000:
                raise ValueError("stale feed or clock drift")
            yield Trade(now, msg["s"], D(msg["p"]), D(msg["q"]), msg["m"], msg["a"]), msg["T"]


def archive(path):
    # Official USD-M aggTrades ZIP, standard seven-column CSV.
    symbol = Path(path).name.split("-aggTrades-")[0]
    with zipfile.ZipFile(path) as z:
        if len(z.namelist()) != 1:
            raise ValueError("expected one CSV")
        with z.open(z.namelist()[0]) as f:
            for i, row in enumerate(csv.reader(io.TextIOWrapper(f, encoding="utf-8-sig"))):
                if i == 0 and row[0] in ("agg_trade_id", "aggTradeId"):
                    continue
                a, p, q, _, _, timestamp, maker = row[:7]
                t = int(timestamp)
                if t >= 1797177600000:
                    raise ValueError("historical study cutoff 2026-12-14 UTC")
                if t < 10**12:
                    raise ValueError("expected ms timestamp")
                yield Trade(t, symbol, D(p), D(q), {"true": True, "false": False}[maker.lower()], int(a)), t


def demo():
    seq = 0
    for cycle, jump in enumerate([False, True]):
        base = cycle*150000
        points = [(i*1000, "100", False) for i in range(30)]
        points += [(30000, "105", False), (30300, "105.4", False),
                   (31000, "105.5", False), (31500, "106.8", False),
                   (32100, "106.9", False)]
        if jump:
            points += [(33000, "120", False), (33800, "121", False)]
        else:
            points += [(33000+i*3000, "103", True) for i in range(13)]
        for dt, p, maker in points:
            seq += 1
            yield Trade(base+dt, "DEMOUSDT", D(p), D(100), maker, seq), base+dt


def playback(file):
    for line in file:
        row = json.loads(line)
        row["price"], row["qty"] = D(row["price"]), D(row["qty"])
        exchange_ms = row.pop("exchange_ms")
        yield Trade(**row), exchange_ms


def unpack(markets):
    return {s: Market(**{key: D(value) for key, value in data.items()})
            for s, data in markets.items()}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mode", choices=["demo", "paper", "replay", "zip"])
    ap.add_argument("files", nargs="*")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--markets", type=Path, help="JSON filters for ZIP")
    ap.add_argument("--symbols", default="ALL")
    ap.add_argument("--long", action="store_true", help="also simulate buying flushes")
    ap.add_argument("--copier", type=D, default=D("200"))
    args = ap.parse_args()
    rules = Rules(allow_long=args.long, copier=args.copier)
    if args.mode == "demo":
        markets = {"DEMOUSDT": Market(D(".01"), D(".001"), D("5"))}
        source = demo()
    elif args.mode == "paper":
        with urlopen("https://fapi.binance.com/fapi/v1/exchangeInfo", timeout=12) as response:
            markets = universe(json.load(response))
        if args.symbols != "ALL":
            markets = {s: markets[s] for s in args.symbols.upper().split(",")}
        source = live(markets)
    elif args.mode == "replay":
        if len(args.files) != 1:
            ap.error("replay expects one tape.jsonl")
        tape = open(args.files[0], encoding="utf8")
        header = json.loads(next(tape))
        if header["rules"] != json.loads(encode(asdict(rules))):
            ap.error("replay needs the same --long and --copier settings")
        markets = unpack(header["markets"])
        source = playback(tape)
    else:
        if not args.markets or not args.files:
            ap.error("zip expects aggTrades ZIPs and --markets")
        markets = unpack(json.loads(args.markets.read_text()))
        source = heapq.merge(*(archive(p) for p in sorted(args.files)), key=lambda x: x[0].t)
    args.out.mkdir(parents=True, exist_ok=False)
    config = dict(markets={k: asdict(m) for k, m in markets.items()}, rules=asdict(rules))
    with (args.out/"events.jsonl").open("x", encoding="utf8") as log, (
            args.out/"tape.jsonl").open("x", encoding="utf8") as output:
        def record(row):
            print(encode(row), file=log, flush=True)
            print(encode(row), flush=True)

        print(encode(config), file=output, flush=True)
        engine = Engine(markets, record, rules)
        status = "incomplete"
        try:
            for trade, ts in source:
                print(encode(dict(vars(trade), exchange_ms=ts)), file=output)
                engine.on(trade)
            if not engine.count:
                raise ValueError("empty feed")
            status = "ended"
        except KeyboardInterrupt:
            status = "interrupted"
        finally:
            report = dict(engine.summary(), status=status, mode=args.mode)
            (args.out/"summary.json").write_text(encode(report)+"\n", encoding="utf8")
            print(encode(report))
            if args.mode == "replay":
                tape.close()


if __name__ == "__main__":
    main()
