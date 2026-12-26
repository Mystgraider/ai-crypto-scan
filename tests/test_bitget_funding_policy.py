import pandas as pd
import pytest

from tools import historical_replay as hr
from tools.bitget_historical_data import BitgetHistoricalData
from tests.test_bitget_historical_data import FakeBitget, ms

H = 3_600_000


def _rows(start, n, step_h=8):
    return [{"timestamp": start + i * step_h * H, "fundingRate": 0.0001 * (i + 1)} for i in range(n)]


def test_policy_default_is_partial_and_validated(monkeypatch):
    monkeypatch.delenv("BACKTEST_FUNDING_POLICY", raising=False)
    assert hr.funding_policy() == "partial"
    monkeypatch.setenv("BACKTEST_FUNDING_POLICY", "STRICT")
    assert hr.funding_policy() == "strict"
    monkeypatch.setenv("BACKTEST_FUNDING_POLICY", "impute")
    with pytest.raises(ValueError):
        hr.funding_policy()


def test_provider_late_start_still_raises_by_default_but_allowed_when_partial():
    req_start = ms("2026-09-01T00:00:00Z")
    first = req_start + 30 * 24 * H           # Bitget only has data starting 30 days after the request start
    provider = BitgetHistoricalData(exchange=FakeBitget(funding=_rows(first, 6)), sleep=lambda _: None)
    end = first + 5 * 8 * H
    with pytest.raises(RuntimeError, match="starts_after_requested_range"):
        provider.fetch_funding("ETH/USDT:USDT", req_start, end)
    frame = provider.fetch_funding("ETH/USDT:USDT", req_start, end, allow_partial_start=True)
    assert len(frame) == 6 and frame.timestamp.iloc[0] == pd.Timestamp(first, unit="ms", tz="UTC")


def test_load_funding_partial_records_first_record_and_never_fabricates():
    start = ms("2026-09-01T00:00:00Z")
    first = start + 30 * 24 * H
    rows = pd.DataFrame(_rows(first, 3))
    rows["timestamp"] = pd.to_datetime(rows["timestamp"], unit="ms", utc=True)

    def fetcher(symbol, s, e, allow_partial_start=False):
        assert allow_partial_start is True
        return rows

    frame, reason, partial = hr.load_funding("ETH/USDT:USDT", start, first + 100 * H, policy="partial", fetcher=fetcher)
    assert reason is None and partial is not None and len(frame) == 3
    assert frame.timestamp.min() >= pd.Timestamp(first, unit="ms", tz="UTC")   # nothing invented before the first record


def test_load_funding_entirely_missing_becomes_explicit_unavailable():
    def fetcher(symbol, s, e, allow_partial_start=False):
        raise RuntimeError("no_bitget_funding:ETH/USDT:USDT_in_requested_range:raw_rows=270")

    frame, reason, partial = hr.load_funding("ETH/USDT:USDT", 0, H, policy="partial", fetcher=fetcher)
    assert frame.empty and list(frame.columns) == ["timestamp", "fundingRate"]
    assert reason.startswith("no_bitget_funding:") and partial is None


def test_unexpected_errors_are_never_swallowed():
    def fetcher(symbol, s, e, allow_partial_start=False):
        raise RuntimeError("bitget_funding_history_api_error:{'code': '40001'}")

    with pytest.raises(RuntimeError, match="api_error"):
        hr.load_funding("ETH/USDT:USDT", 0, H, policy="partial", fetcher=fetcher)


def test_strict_policy_keeps_old_fail_closed_behavior():
    calls = []

    def fetcher(symbol, s, e, allow_partial_start=False):
        calls.append(allow_partial_start)
        raise RuntimeError("bitget_funding:ETH/USDT:USDT_starts_after_requested_range")

    with pytest.raises(RuntimeError, match="starts_after_requested_range"):
        hr.load_funding("ETH/USDT:USDT", 0, H, policy="strict", fetcher=fetcher)
    assert calls == [False]


def test_unavailable_funding_is_neutral_in_replay_and_engine():
    from engines.funding_engine import FundingEngine
    out = FundingEngine().analyze(None)
    assert out["available"] is False and out["funding_pct"] is None
    store = hr.HistoricalStore(candles={}, funding={"ETH/USDT:USDT": pd.DataFrame(columns=["timestamp", "fundingRate"])},
                               oi={}, end=pd.Timestamp("2026-10-01", tz="UTC"))
    assert hr.ReplayExchange(store).fetch_funding_rate("ETH/USDT:USDT") == {"fundingRate": None}


def test_empty_frame_from_fetcher_is_explicit_unavailable_not_a_crash():
    frame, reason, partial = hr.load_funding(
        "ETH/USDT:USDT", 0, H, policy="partial", fetcher=lambda *a, **k: pd.DataFrame()
    )
    assert frame.empty and reason == "empty_bitget_funding:ETH/USDT:USDT" and partial is None
