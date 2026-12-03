CONFIG = {

    # Exchange
    "exchange": "bitget",
    "top_coins_limit": 100,
    "timeframe": "1h",
    "ohlcv_limit": 100,
    "ohlcv_4h_limit": 100,

    # Signal thresholds
    "min_score": 70,
    "signal_score_s": 95,
    "signal_score_a": 82,
    "signal_score_b": 70,
    "signal_score_c": 65,
    # No artificial composite ceiling: S (95+) remains reachable.

    # Direction policy: LONG and SHORT are independently eligible.
    "require_trend_gate": False,
    "require_quality_engine": False,
    "scan_time_budget_sec": 480,

    # Research LONG setup: asymmetric pullback/reclaim; never mirror SHORT.
    "long_setup_enabled": True,
    "long_rsi_floor": 45.0,
    "long_rsi_ceiling": 65.0,
    "long_rsi_4h_ceiling": 70.0,
    "long_min_adx_1h": 25.0,
    "long_min_adx_15m": 20.0,
    "long_max_atr_distance": 1.50,
    "long_require_rrce_stage1": True,
    "long_require_rrce_stage2": False,  # Stage 2 remains measured as RRCE confluence; do not zero the LONG sample until holdout proves it predictive.

    # Research SHORT setup.
    # Keep only the evidence-backed 1H RSI band plus the independently
    # observed 15m anti-late-entry condition. ADX/ATR/EMA20 hard thresholds
    # are intentionally disabled: cross-window replay showed those features
    # were unstable or added little independent discrimination after the
    # broader setup filter. They remain available as telemetry.
    "short_rsi_floor": 50.0,
    "short_rsi_ceiling": 70.0,
    "short_require_15m_not_bearish": True,
    # Closed-candle 4H RSI floor for SHORT only (engines/short_gate.py). Replay
    # evidence: held in discovery, development and an untouched holdout and stays
    # significant after controlling for 1H RSI/ADX. Modest effect; needs forward
    # validation. 0 disables. Fails closed when 4H RSI is unavailable.
    "short_rsi_4h_floor": 50.0,

    # BTC is market context/safety, not the source of coin direction.
    "btc_symbol": "BTC/USDT:USDT",
    "btc_filter_enabled": True,
    "btc_rsi_short_floor": 42,
    "btc_rsi_long_ceil": 72,
    "btc_require_4h_bear_for_short": True,

    "mtf_enabled": True,
    "mtf_reject_counter_trend": False,
    "short_requires_resistance": True,
    "short_resistance_max_pct": 5.0,

    # BTC RANGE only selects the RANGE RRCE profile. It must not impose a
    # TrendEngine score gate on otherwise independent coin directions.

    # RRCE is the sole production authority for structural SL/TP levels.
    "min_rr": 2.0,
    # Maximum account-risk percentage for non-RRCE ATR fallback signals.
    "atr_fallback_max_risk_pct": 0.5,

    "signal_cooldown_hours": 4,
    # No per-run signal cap; all ranked candidates that pass live validation may emit.
    "max_daily_losses": 3,
    # Temporary research mode: bypass daily-loss signal pause until breaker logic is revalidated.
    "circuit_breaker_enabled": False,
    "rs_max_ratio": 8.0,
    "vol_max_ratio": 1.5,
    "max_entry_drift_pct": 0.6,
    "rrce_entry_max_deviation_pct": 0.4,
    "rrce_default_patience_bars": 6,
    "rrce_range_patience_bars": 8,
    # Stage-3 tuning: allow bounded delayed CHOCH confirmation.
    # FVG is an optional entry-zone candidate under the restored semantics.
    "rrce_stage3_confirmation_bars": 6,
    "rrce_default_eq_tolerance_pct": 0.15,
    "rrce_range_eq_tolerance_pct": 0.20,
    "rrce_watchlist_hours": 4,
    "funding_enabled": True,
    "funding_short_block_above": 0.0001,
    "funding_long_block_below": -0.0005,
    "beta_filter_enabled": True,
    "beta_short_block_above": 1.5,
    "oi_enabled": True,
    "db_version": "1.0.0",
    "config_version": "2.3.0",
    "strategy_version": "6.2.0",
}
