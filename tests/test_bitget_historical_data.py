import pandas as pd
import pytest

from tools.bitget_historical_data import BitgetHistoricalData


class FakeBitget:
    def __init__(self, candles=None, funding=None, oi=None, candle_page_size=None, metrics_page_size=None):
        self.candles = candles or []
        self.funding = funding or []
        self.oi = oi or []
        self.candle_page_size = candle_page_size
        self.metrics_page_size = metrics_page_size
        self.funding_calls = []

    def fetch_ohlcv(self, symbol, timeframe, since, limit, params=None):
        rows = sorted(
            row for row in self.candles
            if since <= row[0] <= (params or {}).get("until", 2**63 - 1)
        )
        page_size = self.candle_page_size or limit
        return rows[:min(limit, page_size)]

    def fetch_funding_rate_history(self, symbol, since, limit, params=None):
        self.funding_calls.append({"since": since, "limit": limit, "params": params or {}})
        rows = sorted(
            (row for row in self.funding if row["timestamp"] >= since),
            key=lambda row: row["timestamp"],
        )
        if (params or {}).get("paginate"):
            return rows[:limit]
        page_size = self.metrics_page_size or limit
        return rows[:min(limit, page_size)]

    def fetch_open_interest_history(self, symbol, timeframe, since, limit):
        rows = sorted(
            (row for row in self.oi if row["timestamp"] >= since),
            key=lambda row: row["timestamp"],
        )
        page_size = self.metrics_page_size or limit
        return rows[:min(limit, page_size)]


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


def test_bitget_ohlcv_continues_pagination_after_short_nonterminal_page():
    start = ms("2026-12-01T00:00:00Z")
    rows = [
        [start + hour * 3_600_000, 100 + hour, 103 + hour, 99 + hour, 102 + hour, 10 + hour]
        for hour in range(5)
    ]
    exchange = FakeBitget(candles=rows, candle_page_size=2)
    provider = BitgetHistoricalData(exchange=exchange, sleep=lambda _: None)

    result = provider.fetch_klines("ETH/USDT:USDT", "1h", start, start + 4 * 3_600_000)

    assert len(result) == 5
    assert list(result["close"]) == [102, 103, 104, 105, 106]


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


def test_bitget_funding_continues_after_short_nonterminal_page():
    start = ms("2026-12-01T00:00:00Z")
    rows = [
        {"timestamp": start, "fundingRate": 0.0001},
        {"timestamp": start + 8 * 3_600_000, "fundingRate": -0.0002},
    ]
    provider = BitgetHistoricalData(
        exchange=FakeBitget(funding=rows, metrics_page_size=1),
        sleep=lambda _: None,
    )

    result = provider.fetch_funding("ETH/USDT:USDT", start, start + 8 * 3_600_000)

    assert list(result["fundingRate"]) == [0.0001, -0.0002]



def test_bitget_funding_enables_ccxt_incremental_pagination_and_sized_limit():
    start = ms("2026-12-01T00:00:00Z")
    rows = [
        {"timestamp": start, "fundingRate": 0.0001},
        {"timestamp": start + 8 * 3_600_000, "fundingRate": -0.0002},
    ]
    exchange = FakeBitget(funding=rows)
    provider = BitgetHistoricalData(exchange=exchange, sleep=lambda _: None)

    result = provider.fetch_funding("ETH/USDT:USDT", start, start + 30 * 24 * 3_600_000)

    assert len(result) == 2
    assert exchange.funding_calls[0]["params"]["paginate"] is True
    assert exchange.funding_calls[0]["params"]["paginationCalls"] >= 10
    assert exchange.funding_calls[0]["limit"] >= 30 * 24


def test_bitget_rest_oi_history_uses_v3_endpoint_and_validates_coverage(monkeypatch):
    from tools import bitget_historical_data as module

    start = ms("2026-12-01T00:00:00Z")
    rows = [
        {"timestamp": str(start), "openInterestValue": "1000000"},
        {"timestamp": str(start + 3_600_000), "openInterestValue": "1100000"},
    ]

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"code": "00000", "data": {"list": rows}}

    captured = {}

    def fake_get(url, params, timeout):
        captured.update({"url": url, "params": params, "timeout": timeout})
        return Response()

    monkeypatch.setattr(module.requests, "get", fake_get)
    provider = BitgetHistoricalData(exchange=FakeBitget(), sleep=lambda _: None)
    provider._injected_exchange = False

    result = provider.fetch_oi("ETH/USDT:USDT", start, start + 3_600_000)

    assert captured["url"].endswith("/api/v3/market/open-interest-history")
    assert captured["params"] == {"symbol": "ETHUSDT", "period": "1h"}
    assert list(result["sumOpenInterestValue"]) == [1_000_000, 1_100_000]


def test_bitget_oi_continues_after_short_nonterminal_page():
    start = ms("2026-12-01T00:00:00Z")
    rows = [
        {"timestamp": start, "openInterestValue": 1_000_000},
        {"timestamp": start + 3_600_000, "openInterestValue": 1_100_000},
    ]
    provider = BitgetHistoricalData(
        exchange=FakeBitget(oi=rows, metrics_page_size=1),
        sleep=lambda _: None,
    )

    result = provider.fetch_oi("ETH/USDT:USDT", start, start + 3_600_000)

    assert list(result["sumOpenInterestValue"]) == [1_000_000, 1_100_000]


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

def test_bitget_rest_history_pagination_includes_exclusive_cursor_boundary(monkeypatch):
    from tools import bitget_historical_data as module

    start = ms("2026-12-01T00:00:00Z")
    step = 3_600_000
    returned = [
        [start - step, 99, 101, 98, 100, 8, 800],
        [start, 100, 103, 99, 102, 10, 1020],
        [start + step, 102, 104, 101, 103, 12, 1236],
    ]

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"code": "00000", "data": returned}

    captured = {}

    def fake_get(url, params, timeout):
        captured.update(params)
        return Response()

    monkeypatch.setattr(module.requests, "get", fake_get)
    provider = BitgetHistoricalData(exchange=FakeBitget(), sleep=lambda _: None)
    provider._injected_exchange = False

    result = provider.fetch_klines(
        "ETH/USDT:USDT", "1h", start, start + step
    )

    assert captured["startTime"] == start - 1
    assert captured["endTime"] == start + 2 * step
    assert len(result) == 2
    assert list(result["close"]) == [102, 103]


def test_bitget_rest_history_splits_ranges_into_max_100_candle_pages(monkeypatch):
    from tools import bitget_historical_data as module

    start = ms("2026-12-01T00:00:00Z")
    step = 3_600_000
    all_rows = [
        [start + i * step, 100, 400, 90, 102 + i, 10]
        for i in range(205)
    ]
    requests_seen = []

    class Response:
        def __init__(self, data):
            self.data = data

        def raise_for_status(self):
            return None

        def json(self):
            return {"code": "00000", "data": self.data}

    def fake_get(url, params, timeout):
        requests_seen.append(dict(params))
        selected = [row for row in all_rows if params["startTime"] < row[0] < params["endTime"]]
        return Response(list(reversed(selected[:100])))

    monkeypatch.setattr(module.requests, "get", fake_get)
    provider = BitgetHistoricalData(exchange=FakeBitget(), sleep=lambda _: None)
    provider._injected_exchange = False

    result = provider.fetch_klines("ETH/USDT:USDT", "1h", start, start + 204 * step)

    assert len(requests_seen) == 3
    assert all(request["limit"] == 100 for request in requests_seen)
    assert len(result) == 205
    assert result.iloc[0]["close"] == 102
    assert result.iloc[-1]["close"] == 306
    assert requests_seen[0]["endTime"] == start + 100 * step
    assert requests_seen[1]["startTime"] == start + 100 * step - 1

def test_bitget_rest_funding_uses_native_v3_page_cursor(monkeypatch):
    from tools import bitget_historical_data as module

    start = ms("2026-11-01T00:00:00Z")
    first_page = [
        {
            "fundingRateTimestamp": str(start + index * 8 * 3_600_000),
            "fundingRate": "0.0001",
        }
        for index in range(1, 101)
    ]
    second_page = [
        {"fundingRateTimestamp": str(start), "fundingRate": "-0.0001"},
        {"fundingRateTimestamp": str(start - 8 * 3_600_000), "fundingRate": "0.0002"},
    ]
    calls = []

    class Response:
        def __init__(self, batch):
            self.batch = batch

        def raise_for_status(self):
            return None

        def json(self):
            return {"code": "00000", "data": {"resultList": self.batch}}

    def fake_get(url, params, timeout):
        calls.append((url, dict(params), timeout))
        return Response(first_page if params["cursor"] == "1" else second_page)

    monkeypatch.setattr(module.requests, "get", fake_get)
    provider = BitgetHistoricalData(exchange=FakeBitget(), sleep=lambda _: None)
    provider._injected_exchange = False

    result = provider.fetch_funding(
        "ETH/USDT:USDT", start, start + 100 * 8 * 3_600_000
    )

    assert len(calls) == 2
    assert calls[0][0].endswith("/api/v3/market/history-fund-rate")
    assert calls[0][1] == {
        "category": "USDT-FUTURES",
        "symbol": "ETHUSDT",
        "cursor": "1",
        "limit": 100,
    }
    assert calls[1][1]["cursor"] == "2"
    assert result.iloc[0]["timestamp"] == pd.Timestamp(start, unit="ms", tz="UTC")
    assert result.iloc[-1]["timestamp"] == pd.Timestamp(start + 100 * 8 * 3_600_000, unit="ms", tz="UTC")


def test_live_market_loader_constructs_only_bitget_usdt_swap(monkeypatch):
    from config import CONFIG
    from loaders import market_loader as module

    captured = {}

    class FakeExchange:
        pass

    def fake_bitget(options):
        captured.update(options)
        return FakeExchange()

    monkeypatch.setitem(CONFIG, "exchange", "bitget")
    monkeypatch.setattr(module.ccxt, "bitget", fake_bitget)

    loader = module.MarketLoader()

    assert isinstance(loader.get_exchange(), FakeExchange)
    assert captured == {
        "enableRateLimit": True,
        "options": {
            "defaultType": "swap",
            "fetchCurrencies": False,
        },
    }


def test_live_market_loader_rejects_non_bitget_exchange_without_fallback(monkeypatch):
    import pytest
    from config import CONFIG
    from loaders import market_loader as module

    calls = []
    monkeypatch.setitem(CONFIG, "exchange", "binance")
    monkeypatch.setattr(module.ccxt, "bitget", lambda options: calls.append(options))

    with pytest.raises(ValueError, match="Only Bitget is supported"):
        module.MarketLoader()

    assert calls == []


def test_bitget_funding_rest_pagination_continues_after_short_nonterminal_pages(monkeypatch):
    from tools import bitget_historical_data as module

    start = ms("2026-12-01T00:00:00Z")
    hour = 3_600_000
    pages = {
        "1": [
            {"fundingRateTimestamp": str(start + 24 * hour), "fundingRate": "0.0001"},
            {"fundingRateTimestamp": str(start + 32 * hour), "fundingRate": "0.0002"},
        ],
        "2": [
            {"fundingRateTimestamp": str(start + 8 * hour), "fundingRate": "0.0003"},
            {"fundingRateTimestamp": str(start + 16 * hour), "fundingRate": "0.0004"},
        ],
        "3": [
            {"fundingRateTimestamp": str(start - 8 * hour), "fundingRate": "0.0005"},
            {"fundingRateTimestamp": str(start), "fundingRate": "0.0006"},
        ],
    }
    calls = []

    class Response:
        def __init__(self, batch):
            self.batch = batch

        def raise_for_status(self):
            return None

        def json(self):
            return {"code": "00000", "data": {"resultList": self.batch}}

    def fake_get(url, params, timeout):
        calls.append(dict(params))
        return Response(pages[params["cursor"]])

    monkeypatch.setattr(module.requests, "get", fake_get)
    provider = BitgetHistoricalData(exchange=FakeBitget(), sleep=lambda _: None)
    provider._injected_exchange = False

    result = provider.fetch_funding(
        "ETH/USDT:USDT", start, start + 32 * hour
    )

    assert [call["cursor"] for call in calls] == ["1", "2", "3"]
    assert len(result) == 5
    assert result.iloc[0]["timestamp"] == pd.Timestamp(start, unit="ms", tz="UTC")
    assert result.iloc[-1]["timestamp"] == pd.Timestamp(start + 32 * hour, unit="ms", tz="UTC")
