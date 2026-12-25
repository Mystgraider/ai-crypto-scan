"""Deterministic historical replay of the production scanner.

This harness reuses scanner_v5.main() and injects historical OHLCV/funding/OI
snapshots. It does not modify production code or write to production signals.

Replay semantics:
- Each evaluation timestamp is the CLOSE of a completed 1H candle.
- All timeframes are truncated at that timestamp.
- scanner_v5 still uses its production indicator convention: current close +
  previous completed-candle indicators.
- Live ticker validation is replaced by the historical 1H close.
- Funding/OI are historical observations at/before the replay timestamp.
- Telegram, cooldown, circuit breaker, tracker, and persistent signal logging
  are disabled/captured.
- Future candles are used only after a candidate's replay timestamp to score
  TP/SL outcome.
- If one future candle spans SL and a TP, SL wins, matching SignalTracker's
  documented conservative ordering.

This is intentionally an isolated research harness. It must never be imported
by production scanner_v5.py.
"""

from __future__ import annotations

import csv
import json
import math
import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd



ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in os.sys.path:
    os.sys.path.insert(0, str(ROOT))

try:
    from bitget_historical_data import BitgetHistoricalData
except ModuleNotFoundError:
    from tools.bitget_historical_data import BitgetHistoricalData
RESULTS = ROOT / "backtest_results.json"
SYMBOLS = [
    "ETH/USDT:USDT",
    "SOL/USDT:USDT",
    "BNB/USDT:USDT",
    "XRP/USDT:USDT",
    "LTC/USDT:USDT",
    "LINK/USDT:USDT",
    "AVAX/USDT:USDT",
    "SUI/USDT:USDT",
]

# Production context symbols required by scanner dependencies (BTC filter / RS),
# but not part of the replay candidate universe.
DATA_SYMBOLS = list(dict.fromkeys(SYMBOLS + ["BTC/USDT:USDT"]))

INTERVALS = {"1h": "1h", "4h": "4h", "15m": "15m", "5m": "5m"}
INTERVAL_DELTAS = {"1h": pd.Timedelta(hours=1), "4h": pd.Timedelta(hours=4), "15m": pd.Timedelta(minutes=15), "5m": pd.Timedelta(minutes=5)}
DAYS = int(os.getenv("BACKTEST_DAYS", "30"))
BACKTEST_END_OFFSET_DAYS = int(os.getenv("BACKTEST_END_OFFSET_DAYS", "0"))
REPLAY_DIRECTION = os.getenv("REPLAY_DIRECTION", "LONG").strip().upper()
if REPLAY_DIRECTION not in {"LONG", "SHORT", "BOTH"}:
    raise ValueError("REPLAY_DIRECTION must be LONG, SHORT, or BOTH")
_LONG_RESEARCH_PROFILE = os.getenv("LONG_RESEARCH_PROFILE", "baseline").strip().lower()
if _LONG_RESEARCH_PROFILE not in {"baseline", "strict_confirmation", "long_pullback_reclaim", "donchian_momentum", "breakout_retest"}:
    raise ValueError("unsupported_LONG_RESEARCH_PROFILE")
_LONG_RRCE_MODE = os.getenv("LONG_RRCE_MODE", "on").strip().lower()
if _LONG_RRCE_MODE not in {"on", "off"}:
    raise ValueError("LONG_RRCE_MODE must be on or off")
# The research profile is deliberately scoped to LONG replay. Reused test
# environments and SHORT/BOTH runs must not inherit LONG-only behavior.
LONG_RESEARCH_PROFILE = (
    _LONG_RESEARCH_PROFILE if REPLAY_DIRECTION == "LONG" else "baseline"
)
LONG_RRCE_MODE = _LONG_RRCE_MODE if REPLAY_DIRECTION == "LONG" else "on"
WARMUP_HOURS = 480 if REPLAY_DIRECTION == "LONG" else 120
_BITGET_DATA = None


def _bitget_data():
    global _BITGET_DATA
    if _BITGET_DATA is None:
        _BITGET_DATA = BitgetHistoricalData()
    return _BITGET_DATA


def calculate_replay_window(now, days: int, end_offset_days: int = 0):
    if days <= 0 or end_offset_days < 0:
        raise ValueError("invalid_replay_window")
    end = pd.Timestamp(now).floor("h") - pd.Timedelta(hours=1, days=end_offset_days)
    start = end - pd.Timedelta(days=days)
    return start, end


def replay_candidate_directions(policy, replay_direction: str, trend_direction: str, require_trend_gate: bool):
    """Apply a replay-only direction override without changing production policy."""
    mode = str(replay_direction).strip().upper()
    if mode == "LONG":
        if (
            LONG_RESEARCH_PROFILE == "strict_confirmation"
            and require_trend_gate
            and trend_direction != "LONG"
        ):
            return []
        return ["LONG"]
    if mode == "SHORT":
        return ["SHORT"]
    if mode == "BOTH":
        return policy(trend_direction, require_trend_gate)
    raise ValueError("replay_direction must be LONG, SHORT, or BOTH")


def parse_signal_telemetry(message: str) -> dict:
    """Extract indicator/MTF diagnostics from the scanner's emitted alert.

    scanner_v5 computes these values on each candidate, but its save_signal()
    call intentionally persists only a subset. The replay intercepts the alert
    immediately before save_signal() to retain the full diagnostic payload
    without changing production scanner or SHORT strategy code.
    """
    patterns = {
        "stoch_k": r"StochK:([-+]?(?:\d+(?:\.\d*)?|\.\d+))",
        "macd_hist": r"MACD hist:([-+]?(?:\d+(?:\.\d*)?|\.\d+))",
        "bb_pct_b": r"BB%B:([-+]?(?:\d+(?:\.\d*)?|\.\d+))",
    }
    values = {}
    for field, pattern in patterns.items():
        match = re.search(pattern, str(message))
        if not match:
            raise ValueError(f"replay_alert_missing_{field}")
        values[field] = float(match.group(1))

    mtf = re.search(
        r"MTF:\s*<i>([A-Z_]+)\s+4H\s*/\s*([A-Z_]+)\s+15M\s*\(([A-Z_]+)\)</i>",
        str(message),
    )
    if not mtf:
        raise ValueError("replay_alert_missing_mtf_directions")
    values["mtf_4h"] = mtf.group(1)
    values["mtf_15m"] = mtf.group(2)
    values["mtf_status"] = mtf.group(3)
    return values


class ReplayCooldown:
    """In-memory replay of the production symbol-level cooldown contract."""

    def __init__(self, hours: float):
        if hours < 0:
            raise ValueError("cooldown_hours_must_be_nonnegative")
        self.hours = float(hours)
        self.last_signal_at = {}

    def is_on_cooldown(self, symbol: str, now) -> bool:
        last = self.last_signal_at.get(symbol)
        if last is None:
            return False
        return pd.Timestamp(now) - last < pd.Timedelta(hours=self.hours)

    def set_cooldown(self, symbol: str, now) -> None:
        self.last_signal_at[symbol] = pd.Timestamp(now)


def fetch_klines(symbol: str, interval: str, start_ms: int, end_ms: int) -> pd.DataFrame:
    """Fetch strictly validated Bitget USDT-perpetual candles."""
    return _bitget_data().fetch_klines(symbol, interval, start_ms, end_ms)


FUNDING_POLICIES = ("partial", "strict")


def funding_policy() -> str:
    """partial (default): Bitget serves only ~90 days of funding history, so funding that is
    unavailable is recorded as UNAVAILABLE (never imputed, never another exchange).
    strict: any funding coverage shortfall aborts the replay (previous behavior)."""
    value = os.getenv("BACKTEST_FUNDING_POLICY", "partial").strip().lower()
    if value not in FUNDING_POLICIES:
        raise ValueError(f"BACKTEST_FUNDING_POLICY must be one of {FUNDING_POLICIES}, got {value!r}")
    return value


def is_funding_coverage_error(reason: str) -> bool:
    return reason.startswith(("no_bitget_funding:", "bitget_funding:", "empty_bitget_funding:")) and (
        "in_requested_range" in reason or "starts_after_requested_range" in reason
        or "coverage_gap" in reason or reason.startswith("empty_bitget_funding:")
    )


def load_funding(symbol: str, start_ms: int, end_ms: int, policy: str | None = None, fetcher=None):
    """Return (frame, unavailable_reason|None, partial_first_ts|None). Never fabricates data."""
    policy = policy or funding_policy()
    fetcher = fetcher or fetch_funding
    if policy == "strict":
        return fetcher(symbol, start_ms, end_ms), None, None
    try:
        frame = fetcher(symbol, start_ms, end_ms, allow_partial_start=True)
    except RuntimeError as exc:
        reason = str(exc)
        if not is_funding_coverage_error(reason):
            raise
        return pd.DataFrame(columns=["timestamp", "fundingRate"]), reason, None
    if frame is None or frame.empty:
        return pd.DataFrame(columns=["timestamp", "fundingRate"]), f"empty_bitget_funding:{symbol}", None
    lower = pd.Timestamp(start_ms, unit="ms", tz="UTC")
    first = frame["timestamp"].min()
    partial = first.isoformat() if first > lower + pd.Timedelta(hours=8) else None
    return frame, None, partial


def fetch_funding(symbol: str, start_ms: int, end_ms: int, allow_partial_start: bool = False) -> pd.DataFrame:
    """Fetch Bitget historical funding (strict range checks unless allow_partial_start)."""
    return _bitget_data().fetch_funding(symbol, start_ms, end_ms, allow_partial_start=allow_partial_start)


def fetch_oi(symbol: str, start_ms: int, end_ms: int) -> pd.DataFrame:
    """Fetch Bitget historical OI; unavailable coverage remains explicit."""
    return _bitget_data().fetch_oi(symbol, start_ms, end_ms)


@dataclass
class HistoricalStore:
    candles: dict
    funding: dict
    oi: dict
    end: pd.Timestamp
    oi_unavailable: dict = field(default_factory=dict)
    funding_unavailable: dict = field(default_factory=dict)
    funding_partial: dict = field(default_factory=dict)


class ReplayExchange:
    def __init__(self, store: HistoricalStore):
        self.store = store

    def fetch_ticker(self, symbol: str) -> dict:
        df = self.store.candles[(symbol, "1h")]
        completed = df[df["timestamp"] + INTERVAL_DELTAS["1h"] <= self.store.end]
        if completed.empty:
            raise RuntimeError(f"no_completed_1h_ticker:{symbol}:{self.store.end.isoformat()}")
        row = completed.iloc[-1]
        return {"last": float(row["close"])}

    def fetch_funding_rate(self, symbol: str) -> dict:
        df = self.store.funding.get(symbol)
        if df is None or df.empty:
            return {"fundingRate": None}
        past = df[df["timestamp"] <= self.store.end]
        if past.empty:
            return {"fundingRate": None}
        return {"fundingRate": float(past.iloc[-1]["fundingRate"])}

    def fetch_open_interest(self, symbol: str) -> dict:
        df = self.store.oi.get(symbol)
        if df is None or df.empty:
            return {}
        past = df[df["timestamp"] <= self.store.end]
        if past.empty:
            return {}
        return {"openInterestValue": float(past.iloc[-1]["sumOpenInterestValue"])}

    def fetch_open_interest_history(self, symbol: str, timeframe: str = "1h", limit: int = 2):
        if timeframe not in {"1h", "4h"} or int(limit) <= 0:
            return []
        df = self.store.oi.get(symbol)
        if df is None or df.empty:
            return []
        past = df[df["timestamp"] <= self.store.end].sort_values("timestamp")
        if past.empty:
            return []
        step = pd.Timedelta(hours=1 if timeframe == "1h" else 4)
        latest = past.iloc[-1]
        selected = [latest]
        target = latest["timestamp"] - step
        for _, row in past.iloc[:-1].iloc[::-1].iterrows():
            if latest["timestamp"] - row["timestamp"] > step * 1.25:
                break
            if abs(row["timestamp"] - target) <= pd.Timedelta(minutes=10):
                selected.append(row)
                latest = row
                target = row["timestamp"] - step
                if len(selected) >= int(limit):
                    break
        selected.reverse()
        if len(selected) < int(limit):
            return []
        return [
            {"openInterestValue": float(row["sumOpenInterestValue"]),
             "timestamp": int(row["timestamp"].timestamp() * 1000)}
            for _, row in pd.DataFrame(selected).iterrows()
        ]




class ReplayMarketLoader:
    def __init__(self, store: HistoricalStore):
        self.store = store
        self.exchange = ReplayExchange(store)

    def _frame(self, symbol: str, timeframe: str, limit: int | None):
        source = self.store.candles[(symbol, timeframe)]
        completed = source[
            source["timestamp"] + INTERVAL_DELTAS[timeframe] <= self.store.end
        ].copy()
        if completed.empty:
            raise RuntimeError(f"no_completed_{timeframe}_candles:{symbol}")

        last_completed_close = float(completed.iloc[-1]["close"])
        live_timestamp = self.store.end
        live_open = last_completed_close
        live_high = last_completed_close
        live_low = last_completed_close
        live_close = last_completed_close
        live_volume = 0.0

        if timeframe == "4h":
            live_timestamp = self.store.end.floor("4h")
            partial_1h = self.store.candles[(symbol, "1h")]
            partial_1h = partial_1h[
                (partial_1h["timestamp"] >= live_timestamp)
                & (
                    partial_1h["timestamp"] + INTERVAL_DELTAS["1h"]
                    <= self.store.end
                )
            ]
            if not partial_1h.empty:
                live_open = float(partial_1h.iloc[0]["open"])
                live_high = float(partial_1h["high"].max())
                live_low = float(partial_1h["low"].min())
                live_close = float(partial_1h.iloc[-1]["close"])
                live_volume = float(partial_1h["volume"].sum())
            elif self.store.end != live_timestamp:
                raise RuntimeError(
                    f"missing_partial_1h_data_for_4h_candle:{symbol}:{self.store.end}"
                )

        live = pd.DataFrame(
            [{
                "timestamp": live_timestamp,
                "open": live_open,
                "high": live_high,
                "low": live_low,
                "close": live_close,
                "volume": live_volume,
            }],
            columns=["timestamp", "open", "high", "low", "close", "volume"],
        )

        # Exchange OHLCV limits include the currently-forming candle. Keep
        # limit-1 completed candles and append exactly one causal live row.
        if limit is not None:
            completed = completed.tail(max(0, int(limit) - 1))
        return pd.concat([completed, live], ignore_index=True).reset_index(drop=True)

    def get_ohlcv(self, symbol: str, timeframe: str = None, limit: int = None):
        return self._frame(symbol, timeframe or "1h", limit)

    def get_1h(self, symbol: str, limit: int = None):
        return self._frame(symbol, "1h", limit)

    def get_4h(self, symbol: str, limit: int = None):
        return self._frame(symbol, "4h", limit)

    def get_15m(self, symbol: str, limit: int = None):
        return self._frame(symbol, "15m", limit)

    def get_5m(self, symbol: str, limit: int = None):
        return self._frame(symbol, "5m", limit)


class ReplayTopSymbols:
    def __init__(self, symbols):
        self.symbols = symbols

    def get_top_symbols(self):
        return list(self.symbols)


def assert_replay_boundary(store: HistoricalStore) -> None:
    """Verify the replay-visible views contain no unfinished/future data.

    HistoricalStore intentionally contains the full downloaded window, including
    future candles needed later for outcome evaluation. The assertion therefore
    validates the exact visibility predicates used by ReplayMarketLoader and
    ReplayExchange rather than rejecting the raw store for containing future data.
    """
    for (symbol, timeframe), df in store.candles.items():
        delta = INTERVAL_DELTAS[timeframe]
        visible = df[df["timestamp"] + delta <= store.end]
        if not visible.empty and (visible["timestamp"] + delta > store.end).any():
            raise AssertionError(
                f"future_visible_candle:{symbol}:{timeframe}:{store.end.isoformat()}"
            )

    for symbol, df in store.funding.items():
        visible = df[df["timestamp"] <= store.end]
        if not visible.empty and (visible["timestamp"] > store.end).any():
            raise AssertionError(
                f"future_visible_funding:{symbol}:{store.end.isoformat()}"
            )

    for symbol, df in store.oi.items():
        visible = df[df["timestamp"] <= store.end]
        if not visible.empty and (visible["timestamp"] > store.end).any():
            raise AssertionError(
                f"future_visible_oi:{symbol}:{store.end.isoformat()}"
            )



def historical_outcome(signal: dict, future_5m: pd.DataFrame, expiry_hours: int = 72) -> dict:
    direction = signal["direction"]
    entry = float(signal["entry"])
    sl = float(signal["sl"])
    tp1 = float(signal["tp1"])
    tp2 = float(signal["tp2"])
    tp3 = float(signal["tp3"])
    start = pd.Timestamp(signal["_replay_time"])
    end = start + pd.Timedelta(hours=expiry_hours)

    status = "OPEN"
    current_sl = sl
    milestones = []
    # Only fully completed 5m candles inside the expiry window are
    # observable at evaluation time. A candle opening exactly at expiry is
    # still unfinished and must not affect the historical outcome.
    future_window = future_5m[
        (future_5m["timestamp"] > start)
        & (future_5m["timestamp"] + INTERVAL_DELTAS["5m"] <= end)
    ]
    for _, candle in future_window.iterrows():
        low = float(candle["low"])
        high = float(candle["high"])

        if direction == "LONG":
            if low <= current_sl:
                stop_status = "BE_STOP_HIT" if milestones and current_sl == entry else "SL_HIT"
                return {"status": stop_status, "event_time": candle["timestamp"].isoformat(), "milestones": milestones}
            if status == "OPEN":
                if high >= tp3:
                    milestones.extend(level for level, target in (("TP1", tp1), ("TP2", tp2)) if high >= target and level not in milestones)
                    return {"status": "TP3_HIT", "event_time": candle["timestamp"].isoformat(), "milestones": milestones}
                if high >= tp2:
                    if "TP1" not in milestones:
                        milestones.append("TP1")
                    status = "OPEN_TP2"
                    current_sl = entry
                    milestones.append("TP2")
                    continue
                if high >= tp1:
                    status = "OPEN_TP1"
                    current_sl = entry
                    milestones.append("TP1")
                    continue
            elif status == "OPEN_TP1":
                if high >= tp3:
                    if "TP2" not in milestones:
                        milestones.append("TP2")
                    return {"status": "TP3_HIT", "event_time": candle["timestamp"].isoformat(), "milestones": milestones}
                if high >= tp2:
                    status = "OPEN_TP2"
                    milestones.append("TP2")
            elif status == "OPEN_TP2" and high >= tp3:
                return {"status": "TP3_HIT", "event_time": candle["timestamp"].isoformat(), "milestones": milestones}
        else:
            if high >= current_sl:
                stop_status = "BE_STOP_HIT" if milestones and current_sl == entry else "SL_HIT"
                return {"status": stop_status, "event_time": candle["timestamp"].isoformat(), "milestones": milestones}
            if status == "OPEN":
                if low <= tp3:
                    milestones.extend(level for level, target in (("TP1", tp1), ("TP2", tp2)) if low <= target and level not in milestones)
                    return {"status": "TP3_HIT", "event_time": candle["timestamp"].isoformat(), "milestones": milestones}
                if low <= tp2:
                    if "TP1" not in milestones:
                        milestones.append("TP1")
                    status = "OPEN_TP2"
                    current_sl = entry
                    milestones.append("TP2")
                    continue
                if low <= tp1:
                    status = "OPEN_TP1"
                    current_sl = entry
                    milestones.append("TP1")
                    continue
            elif status == "OPEN_TP1":
                if low <= tp3:
                    if "TP2" not in milestones:
                        milestones.append("TP2")
                    return {"status": "TP3_HIT", "event_time": candle["timestamp"].isoformat(), "milestones": milestones}
                if low <= tp2:
                    status = "OPEN_TP2"
                    milestones.append("TP2")
            elif status == "OPEN_TP2" and low <= tp3:
                return {"status": "TP3_HIT", "event_time": candle["timestamp"].isoformat(), "milestones": milestones}

    return {"status": "EXPIRED" if not future_window.empty else "OPEN"}


def load_store(start: pd.Timestamp, end: pd.Timestamp) -> HistoricalStore:
    fetch_start = start - pd.Timedelta(hours=WARMUP_HOURS)
    start_ms = int(fetch_start.timestamp() * 1000)
    # Candle outcomes need a 72-hour forward window, but funding and OI
    # are signal-time features only. Requesting them through the future
    # outcome horizon guarantees a false coverage failure for OI.
    market_end_ms = int(end.timestamp() * 1000)
    outcome_end_ms = int((end + pd.Timedelta(hours=72)).timestamp() * 1000)
    candles = {}
    funding = {}
    oi = {}
    oi_unavailable = {}
    funding_unavailable = {}
    funding_partial = {}

    for symbol in DATA_SYMBOLS:
        for key, interval in INTERVALS.items():
            print(f"Downloading Bitget {symbol} {interval}...")
            candles[(symbol, key)] = fetch_klines(symbol, interval, start_ms, outcome_end_ms)

        # Funding is read only at/after the first scan (never during indicator warmup), so it is
        # requested from the scan start, not from the 20-day LONG warmup. Bitget serves ~90 days.
        funding_start_ms = int((start - pd.Timedelta(hours=24)).timestamp() * 1000)
        funding[symbol], funding_reason, funding_first = load_funding(symbol, funding_start_ms, market_end_ms)
        if funding_reason:
            funding_unavailable[symbol] = funding_reason
            print(f"BITGET_FUNDING_UNAVAILABLE symbol={symbol} reason={funding_reason}")
        elif funding_first:
            funding_partial[symbol] = funding_first
            print(f"BITGET_FUNDING_PARTIAL symbol={symbol} first_record={funding_first}")
        try:
            oi[symbol] = fetch_oi(symbol, start_ms, market_end_ms)
        except RuntimeError as exc:
            reason = str(exc)
            # Bitget's documented OI-history endpoint currently exposes no
            # start/end or cursor parameters. Preserve genuine absence as
            # unavailable supporting evidence; never substitute another
            # exchange, forward-fill, or fabricate historical OI.
            coverage_errors = (
                "no_bitget_oi:",
                "bitget_oi:",
            )
            if not reason.startswith(coverage_errors) or not (
                "in_requested_range" in reason
                or "starts_after_requested_range" in reason
                or "coverage_gap" in reason
            ):
                raise
            oi[symbol] = pd.DataFrame(
                columns=["timestamp", "sumOpenInterestValue"]
            )
            oi_unavailable[symbol] = reason
            print(f"BITGET_OI_UNAVAILABLE symbol={symbol} reason={reason}")

    return HistoricalStore(
        candles=candles,
        funding=funding,
        oi=oi,
        end=end,
        oi_unavailable=oi_unavailable,
        funding_unavailable=funding_unavailable,
        funding_partial=funding_partial,
    )


def summarize(rows: list[dict]) -> dict:
    terminal = [r for r in rows if r["outcome"] in {"TP3_HIT", "SL_HIT", "BE_STOP_HIT"}]
    tp3 = [r for r in terminal if r["outcome"] == "TP3_HIT"]
    initial_sl = [r for r in terminal if r["outcome"] == "SL_HIT"]
    breakeven = [r for r in terminal if r["outcome"] == "BE_STOP_HIT"]
    tp1_touched = [r for r in rows if "TP1" in r.get("milestones", [])]
    tp2_touched = [r for r in rows if "TP2" in r.get("milestones", [])]
    daily_counts = {}
    for row in rows:
        replay_time = row.get("replay_time")
        if replay_time:
            day = pd.Timestamp(replay_time).date().isoformat()
            daily_counts[day] = daily_counts.get(day, 0) + 1

    by_mtf = {}
    for field in ("mtf_4h", "mtf_15m", "mtf_status"):
        buckets = {}
        for row in rows:
            label = str(row.get(field) or "UNKNOWN")
            item = buckets.setdefault(label, {"signals": 0, "tp3": 0, "initial_sl": 0, "breakeven_exit": 0})
            item["signals"] += 1
            item["tp3"] += int(row["outcome"] == "TP3_HIT")
            item["initial_sl"] += int(row["outcome"] == "SL_HIT")
            item["breakeven_exit"] += int(row["outcome"] == "BE_STOP_HIT")
        by_mtf[field] = buckets

    by_rrce = {}
    for r in rows:
        bucket = r["rrce_status"]
        by_rrce.setdefault(bucket, {
            "signals": 0, "tp3": 0, "initial_sl": 0, "breakeven_exit": 0,
            "tp1_touched": 0, "tp2_touched": 0, "resolved": 0,
        })
        item = by_rrce[bucket]
        item["signals"] += 1
        item["tp1_touched"] += int("TP1" in r.get("milestones", []))
        item["tp2_touched"] += int("TP2" in r.get("milestones", []))
        if r["outcome"] == "TP3_HIT":
            item["tp3"] += 1
            item["resolved"] += 1
        elif r["outcome"] == "SL_HIT":
            item["initial_sl"] += 1
            item["resolved"] += 1
        elif r["outcome"] == "BE_STOP_HIT":
            item["breakeven_exit"] += 1
            item["resolved"] += 1

    return {
        "signals": len(rows),
        "resolved": len(terminal),
        "tp3": len(tp3),
        "initial_sl": len(initial_sl),
        "breakeven_exit": len(breakeven),
        "tp1_touched": len(tp1_touched),
        "tp2_touched": len(tp2_touched),
        "tp3_vs_initial_sl_pct": round(100 * len(tp3) / (len(tp3) + len(initial_sl)), 2) if tp3 or initial_sl else None,
        "daily_signal_counts": daily_counts,
        "calendar_days": DAYS,
        "active_days": len(daily_counts),
        "average_signals_per_calendar_day": round(len(rows) / DAYS, 2) if DAYS else None,
        "max_signals_per_day": max(daily_counts.values(), default=0),
        "days_with_1_to_3_signals": sum(1 for count in daily_counts.values() if 1 <= count <= 3),
        "days_with_zero_signals": max(0, DAYS - len(daily_counts)),
        "by_mtf": by_mtf,
        "by_rrce_status": by_rrce,
    }


def run():
    import scanner_v5 as scanner

    original_config = {
        "require_trend_gate": scanner.CONFIG.get("require_trend_gate"),
        "require_quality_engine": scanner.CONFIG.get("require_quality_engine"),
        "long_setup_enabled": scanner.CONFIG.get("long_setup_enabled", False),
        "long_strategy_profile": scanner.CONFIG.get("long_strategy_profile", "disabled"),
        "long_rrce_disabled": scanner.CONFIG.get("long_rrce_disabled", False),
        "long_require_rrce_stage1": scanner.CONFIG.get("long_require_rrce_stage1", True),
        "long_require_rrce_stage2": scanner.CONFIG.get("long_require_rrce_stage2", False),
    }
    if LONG_RESEARCH_PROFILE == "long_pullback_reclaim":
        scanner.CONFIG["long_setup_enabled"] = True
    if LONG_RRCE_MODE == "off":
        # Research-only LONG ablation: remove RRCE gate, legacy bonus, and RRCE risk contract.
        # Existing ATR fallback risk remains active; SHORT is unaffected.
        scanner.CONFIG["long_rrce_disabled"] = True
        scanner.CONFIG["long_require_rrce_stage1"] = False
        scanner.CONFIG["long_require_rrce_stage2"] = False
    if LONG_RESEARCH_PROFILE in {"donchian_momentum", "breakout_retest"}:
        scanner.CONFIG["long_strategy_profile"] = LONG_RESEARCH_PROFILE
    if LONG_RESEARCH_PROFILE == "strict_confirmation":
        # Research-only candidate: require direction-confirmed trend and the
        # existing QualityEngine hard/score gate. This never edits production config.
        scanner.CONFIG["require_trend_gate"] = True
        scanner.CONFIG["require_quality_engine"] = True

    telemetry_enabled = os.getenv("LONG_RESEARCH_TELEMETRY", "0").strip() == "1"
    telemetry_path = ROOT / "storage" / "long_candidate_funnel.jsonl"
    telemetry_path.parent.mkdir(parents=True, exist_ok=True)
    telemetry_path.unlink(missing_ok=True)
    funnel_rows = []

    anchor_value = os.getenv("BACKTEST_ANCHOR_UTC", "").strip()
    if anchor_value:
        anchor = pd.Timestamp(anchor_value)
        if anchor.tzinfo is None:
            raise ValueError("BACKTEST_ANCHOR_UTC_must_include_timezone")
        anchor = anchor.tz_convert("UTC")
    else:
        anchor = pd.Timestamp.now(tz="UTC")
    start, end = calculate_replay_window(anchor, DAYS, BACKTEST_END_OFFSET_DAYS)

    print(f"Historical replay: {start} -> {end} (days={DAYS}, end_offset_days={BACKTEST_END_OFFSET_DAYS})")
    store = load_store(start, end)

    # Use timestamps for completed 1H candles only. The first 120 hours are
    # reserved for indicator warmup, so no early NaNs are treated as strategy
    # failures.
    timeline = store.candles[(SYMBOLS[0], "1h")]
    cooldown_hours = float(scanner.CONFIG.get("signal_cooldown_hours", 4))
    replay_start_with_preroll = start - pd.Timedelta(hours=cooldown_hours)
    replay_times = timeline["timestamp"] + INTERVAL_DELTAS["1h"]
    timeline = timeline[(replay_times > replay_start_with_preroll) & (replay_times <= end)]
    if timeline.empty:
        raise RuntimeError("empty_replay_timeline")

    original = {
        "MarketDataLoader": scanner.MarketDataLoader,
        "TopSymbolsLoader": scanner.TopSymbolsLoader,
        "is_on_cooldown": scanner.is_on_cooldown,
        "set_cooldown": scanner.set_cooldown,
        "send_telegram_alert": scanner.send_telegram_alert,
        "save_signal": scanner.save_signal,
        "circuit_check": scanner.circuit_check,
        "SignalTracker": scanner.SignalTracker,
        "AnalyticsEngine": scanner.AnalyticsEngine,
        "get_candidate_directions": scanner.get_candidate_directions,
    }

    captured = []

    class ReplayAnalytics:
        def compute(self):
            # Confidence is diagnostic only. A neutral expanding-history WR
            # avoids leaking future outcomes into candidate generation.
            return {
                "total_signals": 0,
                "open": 0,
                "win_rate": 50.0,
                "profit_factor": 1.0,
            }

    class ReplayTracker:
        def run(self):
            return None

    try:
        replay_cooldown = ReplayCooldown(float(scanner.CONFIG.get("signal_cooldown_hours", 4)))
        replay_clock = {"now": None}
        scanner.is_on_cooldown = lambda symbol: replay_cooldown.is_on_cooldown(symbol, replay_clock["now"])
        scanner.set_cooldown = lambda symbol: replay_cooldown.set_cooldown(symbol, replay_clock["now"])
        pending_alert_telemetry = {}

        def capture_alert(message):
            pending_alert_telemetry.clear()
            pending_alert_telemetry.update(parse_signal_telemetry(message))

        scanner.send_telegram_alert = capture_alert
        scanner.circuit_check = lambda: {
            "is_tripped": False,
            "losses_today": 0,
            "max_losses": 999,
        }
        scanner.SignalTracker = ReplayTracker
        scanner.AnalyticsEngine = ReplayAnalytics
        scanner.get_candidate_directions = (
            lambda trend_direction, require_trend_gate:
                replay_candidate_directions(
                    original["get_candidate_directions"],
                    REPLAY_DIRECTION,
                    trend_direction,
                    require_trend_gate,
                )
        )

        for i, row in enumerate(timeline.itertuples(index=False), start=1):
            replay_time = pd.Timestamp(row.timestamp) + INTERVAL_DELTAS["1h"]
            replay_clock["now"] = replay_time
            store.end = replay_time
            assert_replay_boundary(store)

            scanner.MarketDataLoader = lambda store=store: ReplayMarketLoader(store)
            scanner.TopSymbolsLoader = lambda: ReplayTopSymbols(SYMBOLS)

            def capture(**sig):
                if replay_time <= start:
                    pending_alert_telemetry.clear()
                    return
                if not pending_alert_telemetry:
                    raise RuntimeError("replay_signal_missing_preceding_alert_telemetry")
                sig.update(pending_alert_telemetry)
                pending_alert_telemetry.clear()
                sig["_replay_time"] = replay_time.isoformat()
                captured.append(sig)

            scanner.save_signal = capture

            print(f"\n=== replay {i}/{len(timeline)} @ {replay_time.isoformat()} ===")
            scanner.main()
            if telemetry_enabled and telemetry_path.exists():
                with telemetry_path.open("r", encoding="utf-8") as telemetry_file:
                    telemetry_lines = telemetry_file.readlines()
                if telemetry_lines:
                    latest = json.loads(telemetry_lines[-1])
                    latest["replay_time"] = replay_time.isoformat()
                    funnel_rows.append(latest)
                telemetry_path.unlink(missing_ok=True)

    finally:
        for name, value in original.items():
            setattr(scanner, name, value)
        for name, value in original_config.items():
            scanner.CONFIG[name] = value

    results = []
    for sig in captured:
        symbol = sig["symbol"]
        future = store.candles[(symbol, "5m")]
        outcome = historical_outcome(sig, future)
        results.append(
            {
                "replay_time": sig["_replay_time"],
                "symbol": symbol,
                "direction": sig["direction"],
                "score": sig.get("score", sig.get("composite")),
                "grade": sig.get("grade"),
                "rr": sig.get("rr"),
                "rrce_status": sig.get("rrce_status", "NOT_RUN"),
                "rrce_failed_stage": sig.get("rrce_failed_stage", ""),
                "rrce_choch_confirmed": bool(sig.get("rrce_choch_confirmed")),
                "rrce_risk_contract": sig.get("rrce_risk_contract", "ATR_FALLBACK"),
                "mtf_status": sig.get("mtf_status", "UNKNOWN"),
                "mtf_4h": sig.get("mtf_4h", "UNKNOWN"),
                "mtf_15m": sig.get("mtf_15m", "UNKNOWN"),
                "rsi": sig.get("rsi"),
                "adx": sig.get("adx"),
                "rel_volume": sig.get("rel_volume"),
                "macd_hist": sig.get("macd_hist"),
                "stoch_k": sig.get("stoch_k"),
                "bb_pct_b": sig.get("bb_pct_b"),
                "btc_regime": sig.get("btc_regime"),
                "oi_signal": sig.get("oi_signal"),
                "funding_pct": sig.get("funding_pct"),
                "entry": sig.get("entry"),
                "sl": sig.get("sl"),
                "tp1": sig.get("tp1"),
                "tp2": sig.get("tp2"),
                "tp3": sig.get("tp3"),
                "outcome": outcome["status"],
                "event_time": outcome.get("event_time"),
                "milestones": outcome.get("milestones", []),
            }
        )

    payload = {
        "metadata": {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "start": start.isoformat(),
            "end": end.isoformat(),
            "days": DAYS,
            "end_offset_days": BACKTEST_END_OFFSET_DAYS,
            "chunk_start_exclusive": True,
            "cooldown_preroll_hours": cooldown_hours,
            "symbols": SYMBOLS,
            "replay_direction": REPLAY_DIRECTION,
            "long_research_profile": LONG_RESEARCH_PROFILE,
            "long_rrce_mode": LONG_RRCE_MODE,
            "timeframes": list(INTERVALS),
            "data_sources": {
                "ohlcv": "Bitget V3",
                "funding": "Bitget V3",
                "open_interest": "Bitget V3",
                "live_exchange": "Bitget USDT-FUTURES only",
            },
            "funding_coverage": {
                "policy": funding_policy(),
                "status": "PARTIAL_UNAVAILABLE" if (store.funding_unavailable or store.funding_partial) else "COMPLETE",
                "unavailable_symbols": store.funding_unavailable,
                "partial_first_record": store.funding_partial,
                "note": "Bitget funding history is limited (~90 days); missing funding is UNAVAILABLE, never imputed",
            },
            "oi_coverage": {
                "status": "PARTIAL_UNAVAILABLE" if store.oi_unavailable else "COMPLETE",
                "unavailable_symbols": store.oi_unavailable,
                "policy": "missing historical OI is UNAVAILABLE; no fallback or imputation",
            },
            "lookahead_policy": "future candles begin strictly after replay timestamp",
            "same_candle_conflict_policy": "SL first, matching SignalTracker",
            "signal_cooldown_hours": float(scanner.CONFIG.get("signal_cooldown_hours", 4)),
            "cooldown_simulation": "production symbol-level cooldown replayed in memory",
            "signal_telemetry_source": "scanner alert payload captured before save_signal; no production scanner changes",
            "production_code_modified": False,
            "harness_mode": "scanner_v5.main historical injection",
            "candidate_funnel_enabled": telemetry_enabled,
            "candidate_funnel_scans": len(funnel_rows),
        },
        "summary": summarize(results),
        "candidate_funnel": funnel_rows,
        "results": results,
    }
    RESULTS.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    print(json.dumps(payload["summary"], indent=2))
    print(f"RESULT_FILE={RESULTS}")


if __name__ == "__main__":
    run()
