import csv
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from loaders.market_data_loader import MarketDataLoader
from storage import signal_logger
from tracker.signal_tracker import SignalTracker

STEP = timedelta(minutes=5)


class FakeLoader:
    def __init__(self, candles):
        self.candles = candles

    def get_ohlcv_since(self, symbol, timeframe, since_ms, until_ms):
        return pd.DataFrame(
            self.candles,
            columns=["timestamp", "open", "high", "low", "close", "volume"],
        )


def _run(tmp_path, monkeypatch, bars, age=timedelta(hours=6), runs=1):
    """LONG entry 100, SL 98, TP 102/104/106. bars are (index, high, low)."""
    path = tmp_path / "signals.csv"
    monkeypatch.setattr(signal_logger, "SIGNALS_FILE", str(path))
    signal_logger.save_signal("X/USDT", "LONG", 100.0, 98.0, 102.0, 104.0, 106.0)

    now = datetime.now(timezone.utc)
    signal_at = now - age
    rows = signal_logger.load_signals()
    rows[0]["timestamp"] = signal_at.isoformat()
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=signal_logger.FIELDNAMES)
        writer.writeheader()
        writer.writerows(rows)

    first = SignalTracker._first_candle_open(signal_at)
    candles = [
        [pd.Timestamp(first + STEP * i), 100.0, high, low, 100.5, 1.0]
        for i, high, low in bars
    ]
    tracker = SignalTracker.__new__(SignalTracker)
    tracker.loader = FakeLoader(candles)
    for _ in range(runs):
        tracker.run()
    return signal_logger.load_signals()[0], first


def _flat(count):
    return [(i, 101.0, 99.0) for i in range(count)]


def test_touch_hours_before_latest_candle_is_recorded(tmp_path, monkeypatch):
    bars = _flat(40)
    bars[3] = (3, 101.0, 97.0)
    row, first = _run(tmp_path, monkeypatch, bars)
    assert row["status"] == "SL_HIT"
    assert float(row["realized_r"]) == -1.0
    assert row["exit_at"] == (first + STEP * 3).isoformat()


def test_candle_before_entry_is_ignored(tmp_path, monkeypatch):
    bars = [(-1, 107.0, 90.0)] + _flat(10)
    row, _ = _run(tmp_path, monkeypatch, bars)
    assert row["status"] == "OPEN"


def test_breakeven_after_tp1_is_zero_r_and_reruns_are_stable(tmp_path, monkeypatch):
    bars = [(0, 102.5, 100.5), (1, 101.0, 99.5)]
    row, first = _run(tmp_path, monkeypatch, bars, runs=2)
    assert row["status"] == "SL_HIT"
    assert float(row["realized_r"]) == 0.0
    assert row["tp1_hit_at"] == first.isoformat()


def test_tp1_is_not_undone_by_the_initial_low_on_a_later_run(tmp_path, monkeypatch):
    bars = [(0, 101.0, 99.0), (1, 102.5, 100.5), (2, 103.0, 100.5)]
    row, _ = _run(tmp_path, monkeypatch, bars, runs=3)
    assert row["status"] == "OPEN_TP1"
    assert float(row["sl"]) == 100.0


def test_gap_in_history_stops_replay(tmp_path, monkeypatch):
    bars = [(0, 101.0, 99.0), (5, 107.0, 100.5)]
    row, _ = _run(tmp_path, monkeypatch, bars)
    assert row["status"] == "OPEN"


def test_expiry_checks_levels_first(tmp_path, monkeypatch):
    bars = _flat(864)
    bars[800] = (800, 106.5, 100.5)
    row, _ = _run(tmp_path, monkeypatch, bars, age=timedelta(hours=80))
    assert row["status"] == "TP3_HIT"


def test_quiet_signal_expires_only_with_full_history(tmp_path, monkeypatch):
    row, _ = _run(tmp_path, monkeypatch, _flat(864), age=timedelta(hours=80))
    assert row["status"] == "EXPIRED"


@pytest.mark.parametrize("age,status", [(timedelta(hours=80), "OPEN"), (timedelta(days=11), "EXPIRED")])
def test_missing_history_retries_before_expiring(tmp_path, monkeypatch, age, status):
    row, _ = _run(tmp_path, monkeypatch, [], age=age)
    assert row["status"] == status


def test_loader_paginates():
    class Exchange:
        data = [[i * 300_000, 1, 1, 1, 1, 1] for i in range(450)]

        def fetch_ohlcv(self, symbol, timeframe, since, limit):
            return [row for row in self.data if row[0] >= since][:limit]

    loader = MarketDataLoader.__new__(MarketDataLoader)
    loader.exchange = Exchange()
    df = loader.get_ohlcv_since("X", "5m", 0, 449 * 300_000)
    assert len(df) == 450


def test_loader_keeps_first_candle_when_exchange_excludes_since():
    class Exchange:
        data = [[i * 300_000, 1, 1, 1, 1, 1] for i in range(1, 500)]

        def fetch_ohlcv(self, symbol, timeframe, since, limit):
            return [row for row in self.data if row[0] > since][:limit]

    loader = MarketDataLoader.__new__(MarketDataLoader)
    loader.exchange = Exchange()
    df = loader.get_ohlcv_since("X", "5m", 600_000, 449 * 300_000)
    assert len(df) == 448
    assert df.timestamp.iloc[0].value // 1_000_000 == 600_000
    assert df.timestamp.diff().dropna().nunique() == 1
