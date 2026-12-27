"""Signal Tracker — V6.4
==================================
Tracks active signals and persists lifecycle events.

Lifecycle:
    OPEN -> OPEN_TP1 -> OPEN_TP2 -> TP3_HIT
    OPEN/OPEN_TP1/OPEN_TP2 -> SL_HIT

After TP1, SL moves to breakeven and the signal remains active.
Phase 1B also records event timestamps/prices and terminal realized R.

Phase 2D-H.4 adds explicit execution-evidence recording. TP1/TP2/TP3
price milestones do not imply that an order was actually filled.
"""

import math
from datetime import datetime, timezone, timedelta
from storage.signal_logger import (
    load_signals,
    update_signal_tracking,
    record_execution_event,
)
from loaders.market_data_loader import MarketDataLoader

SIGNAL_EXPIRY_HOURS = 72
ACTIVE_STATUSES = {"OPEN", "OPEN_TP1", "OPEN_TP2"}
STATUS_RANK = {"OPEN": 0, "OPEN_TP1": 1, "OPEN_TP2": 2}
TRACK_TIMEFRAME = "5m"
TRACK_CANDLE = timedelta(minutes=5)
# Give up on unavailable history (e.g. delisted symbol) after this long.
STALE_GRACE = timedelta(days=7)


class SignalTracker:

    def __init__(self):
        self.loader = MarketDataLoader()

    @staticmethod
    def _parse_signal_timestamp(value):
        try:
            ts = datetime.fromisoformat(str(value))
        except (TypeError, ValueError) as exc:
            raise ValueError("invalid_signal_timestamp") from exc
        if ts.tzinfo is None or ts.utcoffset() is None:
            raise ValueError("naive_signal_timestamp")
        return ts.astimezone(timezone.utc)

    @staticmethod
    def _realized_r(direction, entry, initial_sl, exit_price):
        risk = abs(entry - initial_sl)
        if risk <= 0:
            return 0.0
        if direction == "LONG":
            return (exit_price - entry) / risk
        return (entry - exit_price) / risk

    def record_partial_execution(
        self,
        symbol: str,
        direction: str,
        entry: float,
        execution_level: str,
        qty_pct: float,
        exit_price: float,
        realized_r: float,
        event_at: str | None = None,
        remaining_position_pct: float | None = None,
    ) -> bool:
        """Record explicit execution evidence without inferring or changing status."""
        return record_execution_event(
            symbol=symbol,
            direction=direction,
            entry=entry,
            execution_level=execution_level,
            qty_pct=qty_pct,
            exit_price=exit_price,
            realized_r=realized_r,
            event_at=event_at,
            remaining_position_pct=remaining_position_pct,
        )

    def run(self):
        active = [s for s in load_signals() if s.get("status") in ACTIVE_STATUSES]
        now = datetime.now(timezone.utc)
        pending = {}

        for sig in active:
            try:
                ts = self._parse_signal_timestamp(sig.get("timestamp"))
            except (TypeError, ValueError) as exc:
                print(f"  ⚠️  {sig.get('symbol', '?')} {sig.get('direction', '?')} → skipped: {exc}")
                continue
            if ts > now:
                print(
                    f"  ⚠️  {sig.get('symbol', '?')} {sig.get('direction', '?')} "
                    "→ skipped: future_signal_timestamp"
                )
                continue
            pending.setdefault(sig["symbol"], []).append((ts, sig))

        if not pending:
            print("📊 Tracker: no active signals")
            return

        print(f"📊 Tracker: checking {sum(map(len, pending.values()))} active signal(s)")

        for symbol, entries in pending.items():
            since = min(self._first_candle_open(ts) for ts, _ in entries)
            until = min(now, max(ts for ts, _ in entries) + timedelta(hours=SIGNAL_EXPIRY_HOURS))
            try:
                df = self.loader.get_ohlcv_since(
                    symbol, TRACK_TIMEFRAME, self._ms(since), self._ms(until)
                )
                candles = [
                    (row.timestamp.to_pydatetime(), float(row.high), float(row.low), float(row.close))
                    for row in df.itertuples(index=False)
                ]
            except Exception as e:
                print(f"  ⚠️  {symbol}: candle fetch failed — {e}")
                candles = []

            for ts, sig in entries:
                try:
                    self._replay(sig, ts, candles, now)
                except (KeyError, TypeError, ValueError) as exc:
                    print(f"  ⚠️  {symbol} {sig.get('direction', '?')} → skipped: {exc}")

    @staticmethod
    def _ms(value):
        return int(value.timestamp() * 1000)

    @staticmethod
    def _first_candle_open(ts):
        """First candle that opens at or after the signal.

        The candle in progress at signal time also holds pre-entry prices, so
        it is never used.
        """
        seconds = TRACK_CANDLE.total_seconds()
        return datetime.fromtimestamp(
            math.ceil(ts.timestamp() / seconds) * seconds, tz=timezone.utc
        )

    def _replay(self, sig, ts, candles, now):
        """Rebuild the lifecycle from entry, then persist only what is new.

        Replaying from the initial stop on every run means a delayed or skipped
        run cannot lose a level touch. Only the gap-free history from the first
        post-entry candle is trusted.
        """
        symbol = sig["symbol"]
        direction = sig["direction"]
        entry = float(sig["entry"])
        sl = float(sig.get("initial_sl") or sig["sl"])
        tp1, tp2, tp3 = (float(sig[key]) for key in ("tp1", "tp2", "tp3"))
        stored_rank = STATUS_RANK[sig["status"]]
        expires_at = ts + timedelta(hours=SIGNAL_EXPIRY_HOURS)
        status = "OPEN"
        expected = self._first_candle_open(ts)

        for opened_at, high, low, close in candles:
            if opened_at < expected:
                continue
            if opened_at != expected or opened_at >= expires_at:
                break
            expected += TRACK_CANDLE

            result = self._check(
                direction, close, entry, sl, tp1, tp2, tp3, status,
                high=high, low=low,
            )
            if not result:
                continue

            status = result["status"]
            terminal = status in {"TP3_HIT", "SL_HIT"}
            if not terminal and STATUS_RANK[status] <= stored_rank:
                sl = result.get("sl", sl)
                continue

            event_price = result["event_price"]
            realized_r = None
            if terminal:
                # A breakeven stop after TP1 is 0R. Partial exits are not
                # fabricated because the schema has no inferred quantities.
                initial_sl = float(sig.get("initial_sl") or sig["sl"])
                realized_r = (
                    self._realized_r(direction, entry, initial_sl, event_price)
                    if status == "TP3_HIT" or sl != entry else 0.0
                )
            new_sl = result.get("sl")
            sl = sl if new_sl is None else new_sl

            updated = update_signal_tracking(
                symbol, direction, entry, status,
                new_sl=new_sl,
                event_at=opened_at.isoformat(),
                event_price=event_price,
                realized_r=realized_r,
                timestamp=sig.get("timestamp"),
            )
            if updated:
                suffix = f" | SL→{new_sl}" if new_sl is not None else ""
                r_suffix = f" | R={realized_r:.2f}" if realized_r is not None else ""
                print(f"  🔄 {symbol} {direction} → {status} @ {event_price:.4f}{suffix}{r_suffix}")
            if terminal:
                return

        if now < expires_at:
            return

        covered = expected >= expires_at
        if not covered and now < expires_at + STALE_GRACE:
            print(f"  ⚠️  {symbol} {direction} → incomplete candle history; will retry")
            return

        update_signal_tracking(
            symbol, direction, entry, "EXPIRED",
            event_at=(expires_at if covered else now).isoformat(),
            timestamp=sig.get("timestamp"),
        )
        print(f"  ⏰ {symbol} {direction} → EXPIRED")

    @staticmethod
    def _long_sl_hit(price, sl):
        return price <= sl

    @staticmethod
    def _long_tp_hit(price, tp):
        return price >= tp

    @staticmethod
    def _short_sl_hit(price, sl):
        return price >= sl

    @staticmethod
    def _short_tp_hit(price, tp):
        return price <= tp

    def _check(
        self,
        direction,
        price,
        entry,
        sl,
        tp1,
        tp2,
        tp3,
        status="OPEN",
        high=None,
        low=None,
    ) -> dict | None:
        """Check lifecycle milestones using candle high/low when available.

        OHLC extremes detect intrabar level touches that the candle close can
        miss. When high/low are omitted, the method preserves its legacy
        close-only behavior and return shape for existing callers/tests.

        SL remains checked first to preserve the existing conservative
        behavior when one candle spans both a stop and a target and exact
        tick ordering is unavailable.
        """
        if direction == "LONG":
            sl_hit = self._long_sl_hit
        elif direction == "SHORT":
            sl_hit = self._short_sl_hit
        else:
            return None

        has_ohlc = high is not None and low is not None
        candle_high = price if high is None else high
        candle_low = price if low is None else low

        def level_hit(level):
            if direction == "LONG":
                return candle_high >= level
            return candle_low <= level

        def result(status_name, event_price=None, sl_value=None):
            outcome = {"status": status_name}
            if sl_value is not None:
                outcome["sl"] = sl_value
            if has_ohlc:
                outcome["event_price"] = price if event_price is None else event_price
            return outcome

        if sl_hit(candle_low if direction == "LONG" else candle_high, sl):
            return result("SL_HIT", sl)

        if status == "OPEN":
            if level_hit(tp3):
                return result("TP3_HIT", tp3)
            if level_hit(tp2):
                return result("OPEN_TP2", tp2, entry)
            if level_hit(tp1):
                return result("OPEN_TP1", tp1, entry)
        elif status == "OPEN_TP1":
            if level_hit(tp3):
                return result("TP3_HIT", tp3)
            if level_hit(tp2):
                return result("OPEN_TP2", tp2)
        elif status == "OPEN_TP2":
            if level_hit(tp3):
                return result("TP3_HIT", tp3)

        return None


if __name__ == "__main__":
    SignalTracker().run()
