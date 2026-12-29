"""Pre-registered LONG v2 backtest. See PREREGISTRATION.md."""
import json

import numpy as np
import pandas as pd

HOUR = 3_600_000
FEE = 0.0012
MAX_HOLD = 72
COLS = ["timestamp", "open", "high", "low", "close", "volume"]


def ema(series, n):
    return series.ewm(span=n, adjust=False, min_periods=n).mean()


def prepare(df):
    df = df.reset_index(drop=True).copy()
    c = df.close
    df["ema20"] = ema(c, 20)
    delta = c.diff()
    up = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    down = (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    df["rsi"] = 100 - 100 / (1 + up / down)
    tr = pd.concat([df.high - df.low, (df.high - c.shift()).abs(), (df.low - c.shift()).abs()], axis=1).max(axis=1)
    df["atr"] = tr.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    df["low10"] = df.low.rolling(10).min()
    df["high48"] = df.high.shift().rolling(48).max()
    df["vol_ratio"] = df.volume / df.volume.shift().rolling(20).mean()
    df["ret7d"] = c / c.shift(168) - 1

    # 4H trend, visible only from the moment the 4H candle closes.
    start = pd.to_datetime(df.timestamp, unit="ms", utc=True)
    h4 = c.set_axis(start).resample("4h").last().dropna()
    fast, slow = ema(h4, 20), ema(h4, 50)
    trend = ((h4 > slow) & (fast > slow)).astype(float)
    trend.index = trend.index + pd.Timedelta("4h")
    closes_at = start + pd.Timedelta("1h")
    df["up4h"] = trend.reindex(pd.DatetimeIndex(closes_at), method="ffill").fillna(0).to_numpy().astype(bool)
    return df


def signals(df, btc):
    btc = btc.set_index("timestamp")
    btc_up = df.timestamp.map(btc.up4h).eq(True)
    base = df.up4h & btc_up
    pull = base & (df.low <= df.ema20) & (df.close > df.ema20) & (df.close > df.open) & df.rsi.between(40, 60)
    return {
        "H1_pullback": pull,
        "H2_breakout": base & (df.close > df.high48) & (df.vol_ratio > 1.5),
        "H3_dip": base & (df.rsi > 30) & (df.rsi.shift() <= 30),
        "H4_strong_pullback": pull & (df.ret7d > df.timestamp.map(btc.ret7d)),
    }


def simulate(df, mask, name):
    o, h, low, c, t = (df[k].to_numpy() for k in ("open", "high", "low", "close", "timestamp"))
    trades, free_from = [], 0
    for i in np.flatnonzero(mask.to_numpy()):
        e = i + 1
        # Only signals whose full 72h outcome window exists.
        if e < free_from or e + MAX_HOLD > len(df) or t[e] - t[i] != HOUR:
            continue
        entry, atr = o[e], df.atr.iat[i]
        if name.endswith("pullback"):
            sl = df.low10.iat[i] - 0.1 * atr
            if not 0 < entry - sl <= 3 * atr:
                continue
        else:
            sl = entry - 2 * atr
        risk = entry - sl
        if not (risk > 0 and sl > 0):
            continue
        tp = entry + risk * (1.5 if name == "H3_dip" else 2.0)
        last = e + MAX_HOLD - 1
        price = c[last]
        for j in range(e, e + MAX_HOLD):
            if low[j] <= sl:
                price, last = min(sl, o[j]), j
                break
            if h[j] >= tp:
                price, last = tp, j
                break
        free_from = last + 1
        trades.append((int(t[e]), (price - entry) / risk - FEE * entry / risk))
    return trades


def stats(trades):
    if not trades:
        return {"n": 0}
    f = pd.DataFrame(trades, columns=["t", "r"])
    when = pd.to_datetime(f.t, unit="ms")
    monthly = f.r.groupby(when.dt.strftime("%Y-%m")).mean()
    days = f.r.groupby(when.dt.date).agg(["sum", "size"]).to_numpy()
    rng = np.random.default_rng(1)
    pick = days[rng.integers(0, len(days), (2000, len(days)))].sum(axis=1)
    return {
        "n": len(f), "net_r": round(f.r.mean(), 3), "win_pct": round(100 * (f.r > 0).mean(), 1),
        "months_positive": f"{(monthly > 0).sum()}/{len(monthly)}",
        "ci_low": round(float(np.quantile(pick[:, 0] / pick[:, 1], 0.025)), 3),
    }


def evaluate(trades, split_ms):
    out = {}
    for name, rows in trades.items():
        found = stats([x for x in rows if x[0] < split_ms])
        positive, total = map(int, found.get("months_positive", "0/1").split("/"))
        survived = bool(found["n"] >= 150 and found.get("net_r", 0) > 0 and positive * 2 >= total)
        result = {"discovery": found, "survived": survived}
        if survived:
            held = stats([x for x in rows if x[0] >= split_ms])
            result["holdout"] = held
            result["PASS"] = bool(held.get("net_r", -1) > 0 and held.get("ci_low", -1) > 0)
        out[name] = result
    return out


def fetch(exchange, symbol, since, until):
    rows, cursor = {}, since
    while cursor < until:
        page = exchange.fetch_ohlcv(symbol, "1h", since=cursor, limit=200)
        fresh = [r for r in page if cursor <= r[0] < until]
        if not fresh:  # not listed yet: move forward
            cursor += 200 * HOUR
            continue
        rows.update({r[0]: r for r in fresh})
        cursor = max(r[0] for r in fresh) + HOUR
    return pd.DataFrame([rows[k] for k in sorted(rows)], columns=COLS)


def main():
    from loaders.market_data_loader import MarketDataLoader
    from scanner_v5 import is_dated_futures, is_stock_token

    exchange = MarketDataLoader().exchange
    markets = exchange.load_markets()
    tickers = exchange.fetch_tickers()
    names = [s for s, m in markets.items() if m.get("swap") and m.get("quote") == "USDT"
             and s in tickers and not is_dated_futures(s) and not is_stock_token(s)
             and str((m.get("info") or {}).get("isRwa", "")).upper() != "YES"]
    names.sort(key=lambda s: tickers[s].get("quoteVolume") or 0, reverse=True)
    names = names[:40]
    print("UNIVERSE", names)

    until = exchange.milliseconds() // HOUR * HOUR
    start = until - 365 * 24 * HOUR
    split = start + 243 * 24 * HOUR
    warmup = start - 30 * 24 * HOUR
    btc = prepare(fetch(exchange, "BTC/USDT:USDT", warmup, until))
    trades, coverage = {}, {}
    for symbol in names:
        raw = btc if symbol.startswith("BTC/") else fetch(exchange, symbol, warmup, until)
        coverage[symbol.split("/")[0]] = len(raw)
        if len(raw) < 500:
            continue
        df = raw if symbol.startswith("BTC/") else prepare(raw)
        for name, mask in signals(df, btc).items():
            trades.setdefault(name, []).extend(simulate(df, mask & (df.timestamp >= start), name))
    print("COVERAGE", json.dumps(coverage))
    print("RESULT " + json.dumps(evaluate(trades, split)))


if __name__ == "__main__":
    main()
