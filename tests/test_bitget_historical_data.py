import pandas as pd
import pytest

from tools.bitget_historical_data import BitgetHistoricalData


class FakeBitget:
    def __init__(self, candles=None, funding=None, oi=None):
        self.candles = candles or []
        self.funding = funding or []
        self.oi = oi or []

    def fetch_ohlcv(self, symbol, timeframe, since, limit, params=None):
        step = int(pd.Timedelta(timeframe).total_seconds() * 1000)
        return [row for row in self.candles if since <= row[0] <= (params or {}).get("until", 2**63 - 1)][:limit]

    def fetch_funding_rate_history(self, symbol, since, limit):
        return [row for row in self.funding if row["timestamp"] >= since][:limit]

    def fetch_open_interest_history(self, symbol, timeframe, since, limit):
        return [row for row in self.oi if row["timestamp"] >= since][:limit]


def ms(value):
    return int(pd.Timestamp(value).timestamp() * 1000)


def test_bitget_ohlcv_normalizes_and_validates_complete_candle_range():
    start = ms("2026-12-01T00:00:00Z")
    rows = [
        [start, 100, 103, 99, 102, 10],
        [start + 300_000, 102, 104, 101, 103, 12],
    ]
    provider = BitgetHistoricalData(exchange=FakeBitget(candles=rows), sleep=lambda _: None)
    result = provider.fetch_klines("ETH/USDT:USDT", "5m", start, start + 300_000)
    assert list(result["close"]) == [102, 103]
    assert str(result["timestamp"].dt.tz) == "UTC"


def test_bitget_ohlcv_fails_closed_on_missing_candle():
    start = ms("2026-12-01T00:00:00Z")
    rows = [[start, 100, 103, 99, 102, 10], [start + 600_000, 102, 104, 101, 103, 12]]
    provider = BitgetHistoricalData(exchange=FakeBitget(candles=rows), sleep=lambda _: None)
    with pytest.raises(RuntimeError, match="coverage_gap"):
        provider.fetch_klines("ETH/USDT:USDT", "5m", start, start + 600_000)


def test_bitget_rejects_non_bitget_or_non_perpetual_symbol_format():
    provider = BitgetHistoricalData(exchange=FakeBitget(), sleep=lambda _: None)
    with pytest.raises(ValueError, match="unsupported_bitget_perpetual_symbol"):
        provider.fetch_klines("ETHUSDT", "1h", 1, 2)


def test_bitget_funding_history_uses_native_rate_and_timestamps():
    start = ms("2026-12-01T00:00:00Z")
    rows = [
        {"timestamp": start, "fundingRate": 0.0001},
        {"timestamp": start + 8 * 3_600_000, "fundingRate": -0.0002},
    ]
    provider = BitgetHistoricalData(exchange=FakeBitget(funding=rows), sleep=lambda _: None)
    result = provider.fetch_funding("ETH/USDT:USDT", start, start + 8 * 3_600_000)
    assert list(result["fundingRate"]) == [0.0001, -0.0002]


def test_bitget_oi_history_fails_closed_when_hourly_coverage_is_missing():
    start = ms("2026-12-01T00:00:00Z")
    rows = [
        {"timestamp": start, "openInterestValue": 1_000_000},
        {"timestamp": start + 2 * 3_600_000, "openInterestValue": 1_100_000},
    ]
    provider = BitgetHistoricalData(exchange=FakeBitget(oi=rows), sleep=lambda _: None)
    with pytest.raises(RuntimeError, match="coverage_gap"):
        provider.fetch_oi("ETH/USDT:USDT", start, start + 2 * 3_600_000)


def test_bitget_oi_history_normalizes_values():
    start = ms("2026-12-01T00:00:00Z")
    rows = [
        {"timestamp": start, "openInterestValue": 1_000_000},
        {"timestamp": start + 3_600_000, "openInterestValue": 1_100_000},
    ]
    provider = BitgetHistoricalData(exchange=FakeBitget(oi=rows), sleep=lambda _: None)
    result = provider.fetch_oi("ETH/USDT:USDT", start, start + 3_600_000)
    assert list(result["sumOpenInterestValue"]) == [1_000_000, 1_100_000]
