"""Read-only Bitget market-breadth data collector (research; no trading, no keys).

Collects 4H candles (~370 days) for the top-N USDT-futures by 24h turnover so market-wide
breadth/direction indicators can be tested offline. Public endpoints only.
"""
import gzip, json, sys, threading, time
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import requests

BASE = "https://api.github.com"  # unused placeholder to keep imports explicit
BITGET = "https://api.bitget.com/api/v3/market/history-candles"
STEP = 14_400_000
TOP_N = int(sys.argv[1]) if len(sys.argv) > 1 else 100
DAYS = int(sys.argv[2]) if len(sys.argv) > 2 else 372
NOW = int(pd.Timestamp.now(tz="UTC").floor("4h").timestamp() * 1000)
_lock = threading.Lock()
_last = [0.0]


def _throttle(min_gap=0.08):
    with _lock:
        wait = _last[0] + min_gap - time.time()
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time()


def top_symbols(n):
    import ccxt
    ex = ccxt.bitget({"options": {"defaultType": "swap"}})
    tick = ex.fetch_tickers()
    rows = []
    for sym, t in tick.items():
        if sym.endswith("/USDT:USDT") and (t.get("quoteVolume") or 0) > 0:
            rows.append((sym, float(t["quoteVolume"])))
    rows.sort(key=lambda x: -x[1])
    return [s for s, _ in rows[:n]]


def fetch(sym):
    code = sym.split("/")[0] + "USDT"
    start = NOW - DAYS * 86_400_000
    cur, out, pages, err = start, [], 0, None
    while cur < NOW:
        p_end = cur + 99 * STEP
        for attempt in range(4):
            try:
                _throttle()
                r = requests.get(BITGET, params={"category": "USDT-FUTURES", "symbol": code, "interval": "4H",
                                                 "startTime": max(0, cur - 1), "endTime": p_end + STEP, "limit": 100, "type": "market"}, timeout=30)
                j = r.json()
                if str(j.get("code")) == "00000":
                    break
                err = str(j)[:160]
                time.sleep(1 + attempt)
            except Exception as e:
                err = repr(e)[:160]
                time.sleep(1 + attempt)
        else:
            return sym, None, f"api_failed:{err}"
        pages += 1
        data = [x for x in (j.get("data") or []) if cur <= int(x[0]) <= p_end]
        out.extend((int(x[0]), float(x[4]), float(x[2]), float(x[3]), float(x[6]) if len(x) > 6 else float(x[5])) for x in data)
        cur = (max(int(x[0]) for x in data) + STEP) if data else p_end + STEP
    if not out:
        return sym, None, "no_data"
    df = pd.DataFrame(out, columns=["ts", "close", "high", "low", "quote_vol"]).drop_duplicates("ts").sort_values("ts")
    df["symbol"] = sym
    return sym, df, f"ok pages={pages}"


def main():
    syms = top_symbols(TOP_N)
    if "BTC/USDT:USDT" not in syms:
        syms.append("BTC/USDT:USDT")
    print("symbols:", len(syms), flush=True)
    frames, report = [], {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        for sym, df, msg in ex.map(fetch, syms):
            if df is None:
                report[sym] = {"status": msg}
                print(sym, msg, flush=True)
                continue
            exp = (df.ts.max() - df.ts.min()) // STEP + 1
            report[sym] = {"status": msg, "bars": int(len(df)), "expected": int(exp), "missing": int(exp - len(df)),
                           "first": str(pd.Timestamp(df.ts.min(), unit="ms", tz="UTC"))}
            frames.append(df)
    allx = pd.concat(frames, ignore_index=True)
    allx.to_csv("breadth_4h.csv.gz", index=False, compression="gzip")
    meta = {"now_utc": str(pd.Timestamp(NOW, unit="ms", tz="UTC")), "symbols_requested": len(syms), "symbols_ok": len(frames),
            "rows": int(len(allx)), "report": report}
    json.dump(meta, open("breadth_meta.json", "w"), indent=1)
    print("rows", len(allx), "symbols_ok", len(frames), "missing_total", sum(v.get("missing", 0) for v in report.values()))


if __name__ == "__main__":
    main()
