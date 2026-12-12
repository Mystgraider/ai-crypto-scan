""""Isolated LONG strategy research gates; completed candles only."""
from __future__ import annotations
from typing import Any
import pandas as pd


def _num(row: pd.Series, key: str) -> float | None:
    try:
        value = float(row[key])
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    return value if pd.notna(value) else None


def _closed(frame: pd.DataFrame | None, minimum: int) -> pd.DataFrame | None:
    if frame is None or len(frame) < minimum + 1:
        return None
    return frame.iloc[:-1].copy()


def evaluate_long_strategy(df_1h: pd.DataFrame, df_4h: pd.DataFrame | None, live_price: float, *, strategy: str) -> dict[str, Any]:
    if strategy not in {"donchian_momentum", "breakout_retest"}:
        raise ValueError("unsupported_long_strategy")
    out: dict[str, Any] = {"valid": False, "setup": strategy.upper(), "reason": None}
    h1, h4 = _closed(df_1h, 22), _closed(df_4h, 5)
    if h1 is None:
        out["reason"] = "insufficient_closed_1h_candles"
        return out
    if h4 is None:
        out["reason"] = "insufficient_closed_4h_candles"
        return out
    c, h4c, h4p = h1.iloc[-1], h4.iloc[-1], h4.iloc[-4]
    required = ((c, ("open", "high", "low", "close", "ema_20", "atr", "rsi", "roc", "macd_hist")),
                (h4c, ("close", "ema_20", "ema_50")), (h4p, ("ema_20",)))
    if any(_num(row, col) is None for row, cols in required for col in cols):
        out["reason"] = "missing_required_closed_candle_indicator"
        return out
    close, op, high, low, ema20, atr, rsi, roc, macd = [_num(c, k) for k in ("close", "open", "high", "low", "ema_20", "atr", "rsi", "roc", "macd_hist")]
    h4close, h4ema20, h4ema50, h4ema20_prior = [_num(row, key) for row, key in ((h4c,"close"),(h4c,"ema_20"),(h4c,"ema_50"),(h4p,"ema_20"))]
    checks = {
        "4h_bullish_regime": h4close > h4ema20 > h4ema50 and h4ema20 > h4ema20_prior,
        "1h_positive_momentum": close > ema20 and roc > 0 and macd > 0 and 48 <= rsi <= 75,
        "live_price_not_chasing": live_price > 0 and atr > 0 and close - .25*atr <= live_price <= close + .75*atr,
    }
    metrics = {"close_1h":close,"ema20_1h":ema20,"atr_1h":atr,"rsi_1h":rsi,"roc_1h":roc,"macd_hist_1h":macd,
               "close_4h":h4close,"ema20_4h":h4ema20,"ema50_4h":h4ema50,"live_price":float(live_price)}
    if strategy == "donchian_momentum":
        prior = h1.iloc[-21:-1]
        if len(prior) != 20:
            out["reason"] = "insufficient_donchian_lookback"
            return out
        level = float(prior["high"].astype(float).max())
        checks["20_bar_close_breakout"] = close > level and high >= close
        metrics["donchian_20_high"] = level
    else:
        level = age = None
        for idx in range(max(20, len(h1)-7), len(h1)-1):
            prior_high = float(h1["high"].iloc[idx-20:idx].astype(float).max())
            if float(h1["close"].iloc[idx]) > prior_high:
                level, age = prior_high, len(h1)-1-idx
        checks["breakout_retest_reclaim"] = (level is not None and 1 <= age <= 6 and
            low <= level + .20*atr and close > level and close > op)
        metrics["breakout_retest_level"] = level
        metrics["breakout_age_bars"] = age
    out.update({"valid": all(checks.values()), "reason": None if all(checks.values()) else "long_strategy_conditions_not_met",
                "checks": checks, "metrics": metrics})
    return out
