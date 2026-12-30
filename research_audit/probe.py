import pandas as pd
from loaders.market_data_loader import MarketDataLoader

loader = MarketDataLoader()
ex = loader.exchange
print("PROBE ccxt", __import__("ccxt").__version__)
iso = lambda ms: pd.to_datetime(ms, unit="ms").strftime("%m-%d %H:%M")
for start in ("2026-10-20", "2026-11-20", "2026-12-05", "2026-12-20", "2026-12-28"):
    since = int(pd.Timestamp(start, tz="UTC").timestamp() * 1000)
    end = since + 72 * 3600_000
    for label, params in (("plain", {}), ("until", {"until": since + 200 * 300_000})):
        try:
            page = ex.fetch_ohlcv("JASMY/USDT:USDT", "5m", since=since, limit=200, params=params)
            print("PROBE", start, label, len(page), iso(page[0][0]) if page else "-", iso(page[-1][0]) if page else "-")
        except Exception as exc:
            print("PROBE", start, label, type(exc).__name__, str(exc)[:200])
    df = loader.get_ohlcv_since("JASMY/USDT:USDT", "5m", since, end)
    gaps = int((df.timestamp.diff() > pd.Timedelta("5min")).sum()) if len(df) else -1
    print("PROBE", start, "loader", len(df), "of 865, gaps", gaps, str(df.timestamp.iloc[0]) if len(df) else "-")
