"""Read-only Bitget market-data probe (research diagnostic, no trading, no keys).

Measures what Bitget really serves so replay coverage rules can be set from facts:
candle history depth, per-symbol candle gaps, funding history depth/spacing, OI endpoint shape.
"""
import json, sys, time
import pandas as pd
import requests

BASE = "https://api.bitget.com/api/v3/market"
SYMBOLS = ["ETHUSDT", "BTCUSDT", "SOLUSDT", "LINKUSDT", "IDUSDT", "GRTUSDT", "ROSEUSDT", "MAGICUSDT"]
IV = {"5m": ("5m", 300_000), "15m": ("15m", 900_000), "1h": ("1H", 3_600_000), "4h": ("4H", 14_400_000)}
NOW = int(pd.Timestamp.now(tz="UTC").timestamp() * 1000)
DAY = 86_400_000
calls = 0


def get(path, params):
    global calls
    calls += 1
    t0 = time.time()
    r = requests.get(BASE + path, params=params, timeout=30)
    dt = time.time() - t0
    try:
        j = r.json()
    except Exception:
        j = {"code": f"http_{r.status_code}", "raw": r.text[:200]}
    time.sleep(0.07)
    return r.status_code, j, dt


def candle_page(sym, iv, start_ms):
    name, step = IV[iv]
    sc, j, dt = get("/history-candles", {"category": "USDT-FUTURES", "symbol": sym, "interval": name,
                                        "startTime": max(0, start_ms - 1), "endTime": start_ms + 100 * step, "limit": 100, "type": "market"})
    data = j.get("data") or []
    ts = sorted(int(x[0]) for x in data)
    return {"http": sc, "code": j.get("code"), "msg": j.get("msg"), "n": len(data), "first": ts[0] if ts else None,
            "last": ts[-1] if ts else None, "secs": round(dt, 2), "row_len": len(data[0]) if data else None}


def depth(sym, iv):
    out = {}
    for age in (30, 60, 90, 115, 130, 150, 180, 240, 365):
        p = candle_page(sym, iv, NOW - age * DAY)
        out[age] = {"n": p["n"], "code": p["code"], "first_age_days": (round((NOW - p["first"]) / DAY, 1) if p["first"] else None)}
    return out


def gaps(sym, iv, age_days, span_days):
    name, step = IV[iv]
    start = NOW - age_days * DAY
    end = start + span_days * DAY
    rows, cur, pages, t0 = [], start, 0, time.time()
    while cur <= end:
        p_end = min(end, cur + 99 * step)
        sc, j, _ = get("/history-candles", {"category": "USDT-FUTURES", "symbol": sym, "interval": name,
                                           "startTime": max(0, cur - 1), "endTime": p_end + step, "limit": 100, "type": "market"})
        pages += 1
        data = [x for x in (j.get("data") or []) if cur <= int(x[0]) <= p_end]
        rows.extend(int(x[0]) for x in data)
        if not data:
            cur = p_end + step
            continue
        newest = max(int(x[0]) for x in data)
        cur = max(newest + step, cur + step)
    ts = pd.to_datetime(sorted(set(rows)), unit="ms", utc=True)
    exp = pd.date_range(start=pd.Timestamp(start, unit="ms", tz="UTC").ceil(f"{step // 1000}s"), end=pd.Timestamp(end, unit="ms", tz="UTC").floor(f"{step // 1000}s"), freq=f"{step // 1000}s")
    missing = exp.difference(pd.DatetimeIndex(ts))
    longest = 0
    run = 0
    prev = None
    for m in missing:
        run = run + 1 if prev is not None and (m - prev) == pd.Timedelta(milliseconds=step) else 1
        longest = max(longest, run)
        prev = m
    return {"expected": len(exp), "got": len(ts), "missing": int(len(missing)), "longest_gap_candles": longest, "pages": pages, "secs": round(time.time() - t0, 1)}


def funding(sym):
    recs, prev_oldest, pages = [], None, 0
    for page in range(1, 101):
        sc, j, _ = get("/history-fund-rate", {"category": "USDT-FUTURES", "symbol": sym, "cursor": str(page), "limit": 100})
        pages += 1
        if str(j.get("code")) != "00000":
            return {"error": j, "pages": pages}
        batch = (j.get("data") or {}).get("resultList") or []
        if not batch:
            break
        ts = [int(x["fundingRateTimestamp"]) for x in batch if x.get("fundingRateTimestamp")]
        recs.extend(ts)
        if prev_oldest is not None and min(ts) >= prev_oldest:
            return {"error": "pagination_stalled", "pages": pages, "records": len(recs)}
        prev_oldest = min(ts)
    s = pd.Series(sorted(set(recs)))
    sp = s.diff().dropna() / 3_600_000 if len(s) > 1 else pd.Series(dtype=float)
    return {"pages": pages, "records": int(len(s)), "oldest_age_days": round((NOW - s.iloc[0]) / DAY, 1) if len(s) else None,
            "newest_age_days": round((NOW - s.iloc[-1]) / DAY, 1) if len(s) else None,
            "spacing_hours_counts": {str(k): int(v) for k, v in sp.round(2).value_counts().head(4).items()}}


def oi(sym):
    sc, j, _ = get("/open-interest-history", {"category": "USDT-FUTURES", "symbol": sym, "period": "1h", "limit": 100})
    data = j.get("data")
    n = len(data.get("list") or data.get("resultList") or []) if isinstance(data, dict) else (len(data) if isinstance(data, list) else None)
    return {"http": sc, "code": j.get("code"), "msg": j.get("msg"), "rows": n, "data_type": type(data).__name__}


def main():
    out = {"now_utc": str(pd.Timestamp(NOW, unit="ms", tz="UTC")), "symbols": {}}
    for sym in SYMBOLS:
        t0 = time.time()
        r = {}
        try:
            r["depth_5m"] = depth(sym, "5m")
            r["depth_4h"] = depth(sym, "4h")
            r["funding"] = funding(sym)
            r["gaps_1h_100d"] = gaps(sym, "1h", 110, 100)
            r["gaps_5m_10d_at_60d"] = gaps(sym, "5m", 60, 10)
            r["oi"] = oi(sym)
        except Exception as e:
            r["exception"] = repr(e)
        r["secs"] = round(time.time() - t0, 1)
        out["symbols"][sym] = r
        print(sym, json.dumps(r)[:1400], flush=True)
    out["http_calls"] = calls
    with open("bitget_probe.json", "w") as f:
        json.dump(out, f, indent=1, default=str)
    print("TOTAL calls", calls)


if __name__ == "__main__":
    main()
