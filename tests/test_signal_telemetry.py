import pandas as pd

from storage import signal_logger
from storage.telemetry import closed_rsi, market_snapshot


class Exchange:
    def fetch_ticker(self, symbol):
        return {"quoteVolume": 1234567.891, "bid": 99.0, "ask": 101.0}

    def fetch_open_interest(self, symbol):
        return {"openInterestAmount": 500.0}


class Broken:
    def fetch_ticker(self, symbol):
        raise RuntimeError("down")

    fetch_open_interest = fetch_ticker


def test_snapshot_values_and_failure_safety():
    assert market_snapshot(Exchange(), "X") == {
        "open_interest": 500.0, "volume_24h_usdt": 1234567.89, "spread_pct": 2.0,
    }
    assert market_snapshot(Broken(), "X") == {"open_interest": "", "volume_24h_usdt": "", "spread_pct": ""}


def test_closed_rsi_skips_the_forming_candle():
    assert closed_rsi(pd.DataFrame({"rsi": [40.0, 55.5, 99.0]})) == 55.5
    assert closed_rsi(None) == ""


def test_new_columns_are_saved_and_old_rows_survive(tmp_path, monkeypatch):
    path = tmp_path / "signals.csv"
    path.write_text("timestamp,symbol,status\n2026-01-01T00:00:00+00:00,OLD,SL_HIT\n")
    monkeypatch.setattr(signal_logger, "SIGNALS_FILE", str(path))
    signal_logger.save_signal("NEW", "SHORT", 1, 1.1, 0.9, 0.8, 0.7, rsi_4h=51.0, open_interest=5.0)
    old, new = signal_logger.load_signals()
    assert (old["symbol"], old["status"], old["rsi_4h"]) == ("OLD", "SL_HIT", "")
    assert (new["rsi_4h"], new["open_interest"]) == ("51.0", "5.0")
