"""Asymmetric LONG pullback/reclaim setup aligned to RRCE context."""
from __future__ import annotations
from typing import Any
import pandas as pd

def _value(row: pd.Series, key: str) -> float | None:
    try:
        value = float(row[key])
    except (KeyError, TypeError, ValueError):
        return None
    return value if pd.notna(value) else None

def evaluate_long_setup(
    df_1h: pd.DataFrame,
    df_4h: pd.DataFrame | None,
    df_15m: pd.DataFrame | None,
    live_price: float,
    *,
    symbol: str | None = None,
    rsi_floor: float = 45.0,
    rsi_ceiling: float = 65.0,
    rsi_4h_ceiling: float = 70.0,
    min_adx_1h: float = 25.0,
    min_adx_15m: float = 20.0,
    max_atr_distance: float = 1.50,
    rrce_stage1: dict[str, Any] | None = None,
    rrce_stage2: dict[str, Any] | None = None,
    require_rrce_stage1: bool = True,
    require_rrce_stage2: bool = False,
) -> dict[str, Any]:
    result = {"valid": False, "setup": "LONG_PULLBACK_RECLAIM", "reason": None, "symbol": symbol}
    if df_1h is None or len(df_1h) < 4:
        result["reason"] = "long_1h_insufficient_data"
        return result
    if df_4h is None or len(df_4h) < 2:
        result["reason"] = "long_4h_insufficient_data"
        return result
    if df_15m is None or len(df_15m) < 4:
        result["reason"] = "long_15m_insufficient_data"
        return result

    h1c, h4c, m15c = df_1h.iloc[:-1], df_4h.iloc[:-1], df_15m.iloc[:-1]
    if len(h1c) < 3 or len(h4c) < 1 or len(m15c) < 3:
        result["reason"] = "long_closed_candle_insufficient_data"
        return result
    h1, h1p, h1pp = h1c.iloc[-1], h1c.iloc[-2], h1c.iloc[-3]
    h4, m15, m15p = h4c.iloc[-1], m15c.iloc[-1], m15c.iloc[-2]
    required = {
        "h1": (h1, ("close", "ema_20", "ema_50", "atr", "rsi", "macd_hist", "adx")),
        "h4": (h4, ("close", "ema_20", "ema_50", "rsi")),
        "m15": (m15, ("close", "ema_20", "ema_50", "macd_hist", "adx")),
        "m15p": (m15p, ("close", "ema_20")),
    }
    for name, (row, keys) in required.items():
        if any(_value(row, key) is None for key in keys):
            result["reason"] = f"long_{name}_indicator_unavailable"
            return result

    hc, he20, he50, hatr, hrsi, hmacd, hadx = [_value(h1, k) for k in ("close", "ema_20", "ema_50", "atr", "rsi", "macd_hist", "adx")]
    hpclose, hpema20 = _value(h1p, "close"), _value(h1p, "ema_20")
    hppclose, hppema20 = _value(h1pp, "close"), _value(h1pp, "ema_20")
    h4close, h4ema20, h4ema50, h4rsi = [_value(h4, k) for k in ("close", "ema_20", "ema_50", "rsi")]
    mc, me20, me50, mmacd, madx = [_value(m15, k) for k in ("close", "ema_20", "ema_50", "macd_hist", "adx")]
    mpc, mpema20 = _value(m15p, "close"), _value(m15p, "ema_20")

    stage1_passed = isinstance(rrce_stage1, dict) and rrce_stage1.get("passed") is True
    stage2_passed = isinstance(rrce_stage2, dict) and rrce_stage2.get("passed") is True
    stage2_reason = str(rrce_stage2.get("reason")) if isinstance(rrce_stage2, dict) and rrce_stage2.get("reason") is not None else None
    stage1_position = _value(pd.Series({"value": rrce_stage1.get("position_pct")}), "value") if isinstance(rrce_stage1, dict) else None

    checks = {
        "rrce_stage1_alignment": stage1_passed if require_rrce_stage1 else True,
        "rrce_stage2_liquidity_alignment": stage2_passed if require_rrce_stage2 else True,
        "4h_bullish_structure": h4ema20 >= h4ema50 and h4close >= h4ema50,
        "4h_not_overbought": h4rsi <= rsi_4h_ceiling,
        "1h_bullish_structure": he20 > he50 and hc >= he50,
        "1h_trend_strength": hadx >= min_adx_1h,
        "1h_rsi_pullback_zone": rsi_floor <= hrsi <= rsi_ceiling,
        "1h_momentum_positive": hmacd > 0.0,
        "1h_reclaim_ema20": (hppclose <= hppema20 and hpclose > hpema20) or (hpclose <= he20 and hc > he20),
        "1h_not_chasing": hc <= he20 + max_atr_distance * hatr,
        "15m_bullish_structure": me20 >= me50 and mc >= me20,
        "15m_trend_strength": madx >= min_adx_15m,
        "15m_reclaim_or_momentum": (mpc <= mpema20 and mc > me20) or mmacd > 0.0,
    }
    live_ok = live_price > 0 and live_price <= he20 + max_atr_distance * hatr
    checks["live_not_chasing"] = live_ok
    valid = all(checks.values())
    result.update({
        "valid": bool(valid),
        "reason": None if valid else "long_setup_conditions_not_met",
        "checks": checks,
        "metrics": {
            "rsi_1h": hrsi, "rsi_4h": h4rsi, "adx_1h": hadx, "adx_15m": madx,
            "atr_1h": hatr, "ema20_1h": he20, "ema50_1h": he50,
            "macd_hist_1h": hmacd, "macd_hist_15m": mmacd, "live_price": float(live_price),
            "rrce_stage1_passed": stage1_passed, "rrce_stage1_position_pct": stage1_position,
            "rrce_stage2_passed": stage2_passed, "rrce_stage2_reason": stage2_reason,
        },
    })
    return result
