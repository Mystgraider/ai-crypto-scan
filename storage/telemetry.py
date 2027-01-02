"""Market context recorded with each sent signal, for later analysis only.

Nothing here affects signal selection. Every value is best-effort: a failed or
missing field is stored as an empty string.
"""
import math


def _number(value, digits=8):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return ""
    return round(value, digits) if math.isfinite(value) else ""


def closed_rsi(df) -> float | str:
    """RSI of the last closed candle (the final row is still forming)."""
    if df is None or len(df) < 2 or "rsi" not in df.columns:
        return ""
    return _number(df["rsi"].iloc[-2], 4)


def market_snapshot(exchange, symbol: str) -> dict:
    snapshot = {"open_interest": "", "volume_24h_usdt": "", "spread_pct": ""}
    try:
        ticker = exchange.fetch_ticker(symbol)
        snapshot["volume_24h_usdt"] = _number(ticker.get("quoteVolume"), 2)
        bid, ask = _number(ticker.get("bid")), _number(ticker.get("ask"))
        if bid and ask and ask >= bid:
            snapshot["spread_pct"] = _number((ask - bid) / ((ask + bid) / 2) * 100, 6)
    except Exception as exc:
        print(f"  ⚠️  {symbol}: ticker telemetry unavailable — {exc}")
    try:
        data = exchange.fetch_open_interest(symbol)
        # Base-coin amount only, so the column never mixes units.
        snapshot["open_interest"] = _number(data.get("openInterestAmount"))
    except Exception as exc:
        print(f"  ⚠️  {symbol}: open interest telemetry unavailable — {exc}")
    return snapshot
