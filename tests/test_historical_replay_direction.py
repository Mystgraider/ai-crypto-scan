from tools.historical_replay import replay_candidate_directions


def test_long_replay_bypasses_production_direction_policy():
    def production_policy(*args, **kwargs):
        return ["SHORT"]

    assert replay_candidate_directions(
        production_policy, "LONG", "SHORT", True
    ) == ["LONG"]


def test_short_replay_is_short_only():
    def production_policy(*args, **kwargs):
        return ["LONG", "SHORT"]

    assert replay_candidate_directions(
        production_policy, "SHORT", "LONG", False
    ) == ["SHORT"]


def test_both_replay_preserves_production_policy():
    expected = ["SHORT"]

    def production_policy(*args, **kwargs):
        return expected

    assert replay_candidate_directions(
        production_policy, "BOTH", "SHORT", True
    ) is expected


def test_invalid_replay_direction_is_rejected():
    import pytest

    with pytest.raises(ValueError, match="replay_direction"):
        replay_candidate_directions(lambda *args: [], "SIDEWAYS", "NONE", False)


def test_long_replay_warmup_covers_indicator_minimum(monkeypatch):
    import importlib
    import tools.historical_replay as replay

    monkeypatch.setenv("REPLAY_DIRECTION", "LONG")
    replay = importlib.reload(replay)
    assert replay.WARMUP_HOURS >= 60 * 4
    assert min(replay.WARMUP_HOURS // 4, 100) == 100

    monkeypatch.setenv("REPLAY_DIRECTION", "LONG")
    importlib.reload(replay)


def test_short_replay_warmup_remains_unchanged(monkeypatch):
    import importlib
    import tools.historical_replay as replay

    monkeypatch.setenv("REPLAY_DIRECTION", "SHORT")
    replay = importlib.reload(replay)
    assert replay.WARMUP_HOURS == 120

    monkeypatch.setenv("REPLAY_DIRECTION", "LONG")
    importlib.reload(replay)


def test_replay_loader_appends_causal_forming_candles(monkeypatch):
    import pandas as pd
    import tools.historical_replay as replay
    from indicators.indicators import Indicators
    from tools.historical_replay import HistoricalStore, ReplayMarketLoader, assert_replay_boundary

    symbol = "TEST/USDT:USDT"
    end = pd.Timestamp("2026-12-04T13:00:00Z")

    def frame(periods, freq, end_time, step):
        delta = pd.Timedelta(freq)
        timestamps = pd.date_range(end=end_time - delta, periods=periods, freq=freq)
        values = [100.0 + i * step for i in range(periods)]
        return pd.DataFrame({
            "timestamp": timestamps,
            "open": values,
            "high": [v + 2 for v in values],
            "low": [v - 2 for v in values],
            "close": [v + 1 for v in values],
            "volume": [10.0] * periods,
        })

    candles = {
        (symbol, "1h"): frame(120, "1h", end, 0.1),
        (symbol, "4h"): frame(110, "4h", end.floor("4h"), 0.4),
        (symbol, "15m"): frame(120, "15min", end, 0.02),
        (symbol, "5m"): frame(120, "5min", end, 0.01),
    }
    store = HistoricalStore(candles=candles, funding={}, oi={}, end=end)
    loader = ReplayMarketLoader(store)

    for timeframe, getter in (
        ("1h", loader.get_1h),
        ("4h", loader.get_4h),
        ("15m", loader.get_15m),
        ("5m", loader.get_5m),
    ):
        result = getter(symbol, limit=100)
        assert len(result) == 100
        assert result.iloc[-1]["timestamp"] <= end
        assert result.iloc[-1]["timestamp"] + replay.INTERVAL_DELTAS[timeframe] > end
        assert len(Indicators.apply(result)) == 100

    one_hour = loader.get_1h(symbol, limit=100)
    assert one_hour.iloc[-1]["timestamp"] == end
    assert one_hour.iloc[-1]["close"] == one_hour.iloc[-2]["close"]

    four_hour = loader.get_4h(symbol, limit=100)
    assert four_hour.iloc[-1]["timestamp"] == end.floor("4h")
    assert four_hour.iloc[-1]["volume"] == 10.0
    assert four_hour.iloc[-1]["open"] == candles[(symbol, "1h")].iloc[-1]["open"]

    assert_replay_boundary(store)
