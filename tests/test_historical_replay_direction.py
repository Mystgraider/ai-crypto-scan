from tools.historical_replay import replay_candidate_directions

from tools.historical_replay import parse_signal_telemetry


def test_replay_captures_full_indicator_and_mtf_telemetry_from_alert():
    message = (
        "📊 <i>ADX:24.5 | RSI:56.2 | StochK:63.7 | Vol:1.4x (NORMAL)</i>\\n"
        "📈 <i>MACD hist:-0.00231 | BB%B:0.684</i>\\n"
        "🟡 MTF: <i>BULLISH 4H / NEUTRAL 15M (CONFIRMED)</i>\\n"
    )
    result = parse_signal_telemetry(message)
    assert result == {
        "stoch_k": 63.7,
        "macd_hist": -0.00231,
        "bb_pct_b": 0.684,
        "mtf_4h": "BULLISH",
        "mtf_15m": "NEUTRAL",
        "mtf_status": "CONFIRMED",
    }


def test_replay_telemetry_parser_fails_closed_when_field_missing():
    import pytest

    message = (
        "📊 <i>ADX:24.5 | RSI:56.2 | StochK:63.7 | Vol:1.4x (NORMAL)</i>\\n"
        "📈 <i>MACD hist:-0.00231</i>\\n"
        "🟡 MTF: <i>BULLISH 4H / NEUTRAL 15M (CONFIRMED)</i>\\n"
    )
    with pytest.raises(ValueError, match="replay_alert_missing_bb_pct_b"):
        parse_signal_telemetry(message)


def test_replay_telemetry_parser_supports_degraded_mtf_markers():
    message = (
        "📊 <i>ADX:35 | RSI:51 | StochK:48 | Vol:0.9x (NORMAL)</i>\\n"
        "📈 <i>MACD hist:0 | BB%B:0.5</i>\\n"
        "⬜ MTF: <i>PROXY 4H / UNKNOWN 15M (ALLOWED)</i>\\n"
    )
    result = parse_signal_telemetry(message)
    assert result["mtf_4h"] == "PROXY"
    assert result["mtf_15m"] == "UNKNOWN"
    assert result["mtf_status"] == "ALLOWED"



def test_replay_window_chunks_are_contiguous_and_non_overlapping():
    import pandas as pd
    from tools.historical_replay import calculate_replay_window

    now = pd.Timestamp("2026-12-06T12:37:00Z")
    recent_start, recent_end = calculate_replay_window(now, 30, 0)
    older_start, older_end = calculate_replay_window(now, 30, 30)

    assert recent_end == pd.Timestamp("2026-12-06T11:00:00Z")
    assert older_end == recent_start
    assert older_start == recent_start - pd.Timedelta(days=30)


def test_replay_window_rejects_invalid_ranges():
    import pytest
    from tools.historical_replay import calculate_replay_window

    with pytest.raises(ValueError, match="invalid_replay_window"):
        calculate_replay_window("2026-12-06T00:00:00Z", 0, 0)
    with pytest.raises(ValueError, match="invalid_replay_window"):
        calculate_replay_window("2026-12-06T00:00:00Z", 30, -1)


def test_long_replay_baseline_bypasses_production_direction_policy(monkeypatch):
    import tools.historical_replay as replay

    monkeypatch.setattr(replay, "LONG_RESEARCH_PROFILE", "baseline")

    def production_policy(*args, **kwargs):
        return ["SHORT"]

    assert replay_candidate_directions(
        production_policy, "LONG", "SHORT", True
    ) == ["LONG"]


def test_long_strict_confirmation_replay_respects_long_trend_gate(monkeypatch):
    import tools.historical_replay as replay

    monkeypatch.setattr(replay, "LONG_RESEARCH_PROFILE", "strict_confirmation")

    def production_policy(*args, **kwargs):
        return ["LONG"]

    assert replay_candidate_directions(
        production_policy, "LONG", "SHORT", True
    ) == []
    assert replay_candidate_directions(
        production_policy, "LONG", "LONG", True
    ) == ["LONG"]
    assert replay_candidate_directions(
        production_policy, "LONG", "SHORT", False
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

def test_long_break_even_stop_is_not_counted_as_initial_stop_loss():
    import pandas as pd
    from tools.historical_replay import historical_outcome

    signal = {
        "direction": "LONG", "entry": 100.0, "sl": 95.0,
        "tp1": 105.0, "tp2": 110.0, "tp3": 115.0,
        "_replay_time": "2026-12-01T00:00:00+00:00",
    }
    future = pd.DataFrame([
        {"timestamp": pd.Timestamp("2026-12-01T00:05:00Z"), "low": 99.0, "high": 106.0},
        {"timestamp": pd.Timestamp("2026-12-01T00:10:00Z"), "low": 100.0, "high": 102.0},
    ])
    result = historical_outcome(signal, future)
    assert result["status"] == "BE_STOP_HIT"
    assert result["milestones"] == ["TP1"]


def test_long_initial_stop_remains_initial_stop_loss():
    import pandas as pd
    from tools.historical_replay import historical_outcome

    signal = {
        "direction": "LONG", "entry": 100.0, "sl": 95.0,
        "tp1": 105.0, "tp2": 110.0, "tp3": 115.0,
        "_replay_time": "2026-12-01T00:00:00+00:00",
    }
    future = pd.DataFrame([
        {"timestamp": pd.Timestamp("2026-12-01T00:05:00Z"), "low": 94.0, "high": 101.0},
    ])
    result = historical_outcome(signal, future)
    assert result["status"] == "SL_HIT"
    assert result["milestones"] == []


def test_short_break_even_stop_is_separated_from_initial_stop():
    import pandas as pd
    from tools.historical_replay import historical_outcome

    signal = {
        "direction": "SHORT", "entry": 100.0, "sl": 105.0,
        "tp1": 95.0, "tp2": 90.0, "tp3": 85.0,
        "_replay_time": "2026-12-01T00:00:00+00:00",
    }
    future = pd.DataFrame([
        {"timestamp": pd.Timestamp("2026-12-01T00:05:00Z"), "low": 94.0, "high": 101.0},
        {"timestamp": pd.Timestamp("2026-12-01T00:10:00Z"), "low": 98.0, "high": 100.0},
    ])
    result = historical_outcome(signal, future)
    assert result["status"] == "BE_STOP_HIT"
    assert result["milestones"] == ["TP1"]


def test_summary_separates_tp3_initial_sl_and_break_even():
    from tools.historical_replay import summarize

    result = summarize([
        {"outcome": "TP3_HIT", "rrce_status": "QUALIFIED", "milestones": ["TP1", "TP2"]},
        {"outcome": "SL_HIT", "rrce_status": "NONQUALIFYING", "milestones": []},
        {"outcome": "BE_STOP_HIT", "rrce_status": "NONQUALIFYING", "milestones": ["TP1"]},
        {"outcome": "EXPIRED", "rrce_status": "QUALIFIED", "milestones": []},
    ])
    assert result["signals"] == 4
    assert result["resolved"] == 3
    assert result["tp3"] == 1
    assert result["initial_sl"] == 1
    assert result["breakeven_exit"] == 1
    assert result["tp1_touched"] == 2
    assert result["tp2_touched"] == 1
    assert result["by_rrce_status"]["NONQUALIFYING"]["initial_sl"] == 1
    assert result["by_rrce_status"]["NONQUALIFYING"]["breakeven_exit"] == 1




def test_long_single_candle_tp3_records_all_milestones():
    import pandas as pd
    from tools.historical_replay import historical_outcome

    signal = {
        "direction": "LONG", "entry": 100.0, "sl": 95.0,
        "tp1": 105.0, "tp2": 110.0, "tp3": 115.0,
        "_replay_time": "2026-12-01T00:00:00+00:00",
    }
    future = pd.DataFrame([
        {"timestamp": pd.Timestamp("2026-12-01T00:05:00Z"), "low": 101.0, "high": 116.0},
    ])
    result = historical_outcome(signal, future)
    assert result["status"] == "TP3_HIT"
    assert result["milestones"] == ["TP1", "TP2"]


def test_long_tp3_after_tp1_records_tp2_milestone():
    import pandas as pd
    from tools.historical_replay import historical_outcome

    signal = {
        "direction": "LONG", "entry": 100.0, "sl": 95.0,
        "tp1": 105.0, "tp2": 110.0, "tp3": 115.0,
        "_replay_time": "2026-12-01T00:00:00+00:00",
    }
    future = pd.DataFrame([
        {"timestamp": pd.Timestamp("2026-12-01T00:05:00Z"), "low": 101.0, "high": 106.0},
        {"timestamp": pd.Timestamp("2026-12-01T00:10:00Z"), "low": 101.0, "high": 116.0},
    ])
    result = historical_outcome(signal, future)
    assert result["status"] == "TP3_HIT"
    assert result["milestones"] == ["TP1", "TP2"]


def test_short_single_candle_tp3_records_all_milestones():
    import pandas as pd
    from tools.historical_replay import historical_outcome

    signal = {
        "direction": "SHORT", "entry": 100.0, "sl": 105.0,
        "tp1": 95.0, "tp2": 90.0, "tp3": 85.0,
        "_replay_time": "2026-12-01T00:00:00+00:00",
    }
    future = pd.DataFrame([
        {"timestamp": pd.Timestamp("2026-12-01T00:05:00Z"), "low": 84.0, "high": 99.0},
    ])
    result = historical_outcome(signal, future)
    assert result["status"] == "TP3_HIT"
    assert result["milestones"] == ["TP1", "TP2"]


def test_same_candle_initial_stop_and_tp_uses_conservative_stop_first():
    import pandas as pd
    from tools.historical_replay import historical_outcome

    signal = {
        "direction": "LONG", "entry": 100.0, "sl": 95.0,
        "tp1": 105.0, "tp2": 110.0, "tp3": 115.0,
        "_replay_time": "2026-12-01T00:00:00+00:00",
    }
    future = pd.DataFrame([
        {"timestamp": pd.Timestamp("2026-12-01T00:05:00Z"), "low": 94.0, "high": 116.0},
    ])
    result = historical_outcome(signal, future)
    assert result["status"] == "SL_HIT"
    assert result["milestones"] == []


def test_replay_cooldown_matches_production_symbol_level_window():
    import pandas as pd
    from tools.historical_replay import ReplayCooldown

    cooldown = ReplayCooldown(4)
    start = pd.Timestamp("2026-12-01T00:00:00Z")
    assert cooldown.is_on_cooldown("ETH/USDT:USDT", start) is False
    cooldown.set_cooldown("ETH/USDT:USDT", start)
    assert cooldown.is_on_cooldown("ETH/USDT:USDT", start + pd.Timedelta(hours=3, minutes=59)) is True
    assert cooldown.is_on_cooldown("ETH/USDT:USDT", start + pd.Timedelta(hours=4)) is False
    assert cooldown.is_on_cooldown("SOL/USDT:USDT", start + pd.Timedelta(hours=1)) is False


def test_replay_summary_reports_daily_signal_density():
    from tools.historical_replay import summarize

    rows = [
        {"outcome": "SL_HIT", "rrce_status": "NONQUALIFYING", "milestones": [], "replay_time": "2026-12-01T00:00:00+00:00", "mtf_4h": "BULLISH"},
        {"outcome": "TP3_HIT", "rrce_status": "NONQUALIFYING", "milestones": ["TP1", "TP2"], "replay_time": "2026-12-01T04:00:00+00:00", "mtf_4h": "BULLISH"},
        {"outcome": "BE_STOP_HIT", "rrce_status": "NONQUALIFYING", "milestones": ["TP1"], "replay_time": "2026-12-02T00:00:00+00:00", "mtf_4h": "NEUTRAL"},
    ]
    result = summarize(rows)
    assert result["daily_signal_counts"] == {"2026-12-01": 2, "2026-12-02": 1}
    assert result["max_signals_per_day"] == 2
    assert result["days_with_1_to_3_signals"] == 2
    assert result["by_mtf"]["mtf_4h"]["BULLISH"]["tp3"] == 1


def test_merge_replay_chunks_requires_contiguous_long_windows():
    import pytest
    from tools.merge_replay_chunks import combine_payloads

    older = {
        "metadata": {"replay_direction": "LONG", "days": 30, "end_offset_days": 65,
                     "start": "2026-10-07T11:00:00Z", "end": "2026-11-06T11:00:00Z"},
        "results": [{"replay_time": "2026-10-08T00:00:00Z", "symbol": "ETH/USDT:USDT",
                     "direction": "LONG", "outcome": "SL_HIT", "rrce_status": "NOT_RUN", "milestones": []}],
    }
    recent = {
        "metadata": {"replay_direction": "LONG", "days": 30, "end_offset_days": 35,
                     "start": "2026-11-06T11:00:00Z", "end": "2026-12-06T11:00:00Z"},
        "results": [{"replay_time": "2026-11-07T00:00:00Z", "symbol": "BTC/USDT:USDT",
                     "direction": "LONG", "outcome": "TP3_HIT", "rrce_status": "NOT_RUN", "milestones": ["TP1", "TP2"]}],
    }
    combined = combine_payloads([recent, older])
    assert combined["metadata"]["days"] == 60
    assert len(combined["results"]) == 2
    assert combined["results"][0]["replay_time"] < combined["results"][1]["replay_time"]
    assert combined["summary"]["signals"] == 2

    broken = dict(recent)
    broken["metadata"] = dict(recent["metadata"], start="2026-11-06T12:00:00Z")
    with pytest.raises(ValueError, match="not_contiguous"):
        combine_payloads([older, broken])


def test_merge_replay_chunks_rejects_duplicate_signals():
    import pytest
    from tools.merge_replay_chunks import combine_payloads

    row = {"replay_time": "2026-11-07T00:00:00Z", "symbol": "ETH/USDT:USDT",
           "direction": "LONG", "outcome": "SL_HIT", "rrce_status": "NOT_RUN", "milestones": []}
    older = {"metadata": {"replay_direction": "LONG", "days": 30, "end_offset_days": 65,
                          "start": "2026-10-07T11:00:00Z", "end": "2026-11-06T11:00:00Z"}, "results": [row]}
    recent = {"metadata": {"replay_direction": "LONG", "days": 30, "end_offset_days": 35,
                           "start": "2026-11-06T11:00:00Z", "end": "2026-12-06T11:00:00Z"}, "results": [row]}
    with pytest.raises(ValueError, match="duplicate_replay_signal"):
        combine_payloads([older, recent])


def test_merge_replay_chunks_cli_runs_from_clean_working_directory(tmp_path):
    import json
    import subprocess
    import sys
    from pathlib import Path

    chunks_dir = tmp_path / "chunks"
    older_dir = chunks_dir / "long-shadow-replay-older-30d"
    recent_dir = chunks_dir / "long-shadow-replay-recent-30d"
    older_dir.mkdir(parents=True)
    recent_dir.mkdir(parents=True)

    older = {
        "metadata": {
            "replay_direction": "LONG",
            "days": 30,
            "end_offset_days": 65,
            "start": "2026-10-07T11:00:00Z",
            "end": "2026-11-06T11:00:00Z",
        },
        "results": [{
            "replay_time": "2026-10-08T00:00:00Z",
            "symbol": "ETH/USDT:USDT",
            "direction": "LONG",
            "outcome": "SL_HIT",
            "rrce_status": "NOT_RUN",
            "milestones": [],
        }],
    }
    recent = {
        "metadata": {
            "replay_direction": "LONG",
            "days": 30,
            "end_offset_days": 35,
            "start": "2026-11-06T11:00:00Z",
            "end": "2026-12-06T11:00:00Z",
        },
        "results": [{
            "replay_time": "2026-11-07T00:00:00Z",
            "symbol": "BTC/USDT:USDT",
            "direction": "LONG",
            "outcome": "TP3_HIT",
            "rrce_status": "NOT_RUN",
            "milestones": ["TP1", "TP2"],
        }],
    }
    (older_dir / "backtest_results.json").write_text(json.dumps(older), encoding="utf-8")
    (recent_dir / "backtest_results.json").write_text(json.dumps(recent), encoding="utf-8")

    repository_root = Path(__file__).resolve().parents[1]
    script = repository_root / "tools" / "merge_replay_chunks.py"
    output = tmp_path / "backtest_results_60d.json"
    completed = subprocess.run(
        [
            sys.executable,
            str(script),
            "--input-dir",
            str(chunks_dir),
            "--output",
            str(output),
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "COMBINED_RESULT_FILE=" in completed.stdout
    combined = json.loads(output.read_text(encoding="utf-8"))
    assert combined["metadata"]["days"] == 60
    assert combined["summary"]["signals"] == 2
    assert [row["symbol"] for row in combined["results"]] == [
        "ETH/USDT:USDT",
        "BTC/USDT:USDT",
    ]


def test_long_pullback_reclaim_profile_is_supported_for_long_only(monkeypatch):
    import importlib
    import tools.historical_replay as replay

    monkeypatch.setenv("REPLAY_DIRECTION", "LONG")
    monkeypatch.setenv("LONG_RESEARCH_PROFILE", "long_pullback_reclaim")
    replay = importlib.reload(replay)
    assert replay.LONG_RESEARCH_PROFILE == "long_pullback_reclaim"

    monkeypatch.setenv("REPLAY_DIRECTION", "SHORT")
    replay = importlib.reload(replay)
    assert replay.LONG_RESEARCH_PROFILE == "baseline"

    monkeypatch.setenv("REPLAY_DIRECTION", "LONG")
    monkeypatch.setenv("LONG_RESEARCH_PROFILE", "baseline")
    importlib.reload(replay)


def test_long_rrce_mode_is_scoped_to_long_replay(monkeypatch):
    import importlib
    import tools.historical_replay as replay

    monkeypatch.setenv("REPLAY_DIRECTION", "LONG")
    monkeypatch.setenv("LONG_RRCE_MODE", "off")
    replay = importlib.reload(replay)
    assert replay.LONG_RRCE_MODE == "off"

    monkeypatch.setenv("REPLAY_DIRECTION", "SHORT")
    replay = importlib.reload(replay)
    assert replay.LONG_RRCE_MODE == "on"

    monkeypatch.setenv("REPLAY_DIRECTION", "BOTH")
    replay = importlib.reload(replay)
    assert replay.LONG_RRCE_MODE == "on"

    monkeypatch.setenv("REPLAY_DIRECTION", "LONG")
    monkeypatch.setenv("LONG_RRCE_MODE", "on")
    importlib.reload(replay)


def test_replay_windows_share_identical_anchor_across_all_matrix_offsets():
    import pandas as pd
    from tools.historical_replay import calculate_replay_window

    anchor = pd.Timestamp("2026-12-12T08:00:00Z")
    recent_start, recent_end = calculate_replay_window(anchor, 30, 35)
    older_start, older_end = calculate_replay_window(anchor, 30, 65)

    assert older_end == recent_start
    assert older_start == recent_start - pd.Timedelta(days=30)
    assert recent_end == anchor - pd.Timedelta(hours=1, days=35)
    assert older_end == anchor - pd.Timedelta(hours=1, days=65)


def test_merge_replay_chunks_supports_three_contiguous_30d_windows_and_funnel():
    import pandas as pd
    from tools.merge_replay_chunks import combine_payloads

    anchor = pd.Timestamp("2026-12-12T08:00:00Z")
    payloads = []
    for offset in (95, 65, 35):
        end = anchor.floor("h") - pd.Timedelta(hours=1, days=offset)
        start = end - pd.Timedelta(days=30)
        payloads.append({
            "metadata": {
                "replay_direction": "LONG",
                "days": 30,
                "end_offset_days": offset,
                "start": start.isoformat(),
                "end": end.isoformat(),
            },
            "candidate_funnel": [{"replay_time": start.isoformat(), "candidate_fate_counts_pre_ranking": {}}],
            "results": [],
        })

    combined = combine_payloads(payloads)
    assert combined["metadata"]["days"] == 90
    assert len(combined["metadata"]["chunks"]) == 3
    assert combined["metadata"]["candidate_funnel_scans"] == 3
    assert len(combined["candidate_funnel"]) == 3


def test_load_store_uses_forward_horizon_only_for_candles(monkeypatch):
    import pandas as pd
    import tools.historical_replay as replay

    start = pd.Timestamp("2026-12-01T00:00:00Z")
    end = pd.Timestamp("2026-12-08T00:00:00Z")
    calls = {"candles": [], "funding": [], "oi": []}

    monkeypatch.setattr(replay, "DATA_SYMBOLS", ["ETH/USDT:USDT"])
    monkeypatch.setattr(replay, "INTERVALS", {"1h": "1h"})
    monkeypatch.setattr(replay, "WARMUP_HOURS", 480)

    def fake_klines(symbol, timeframe, start_ms, end_ms):
        calls["candles"].append((start_ms, end_ms))
        return pd.DataFrame()

    def fake_funding(symbol, start_ms, end_ms, allow_partial_start=False):
        calls["funding"].append((start_ms, end_ms))
        return pd.DataFrame()

    def fake_oi(symbol, start_ms, end_ms):
        calls["oi"].append((start_ms, end_ms))
        return pd.DataFrame()

    monkeypatch.setattr(replay, "fetch_klines", fake_klines)
    monkeypatch.setattr(replay, "fetch_funding", fake_funding)
    monkeypatch.setattr(replay, "fetch_oi", fake_oi)

    replay.load_store(start, end)

    expected_start = int((start - pd.Timedelta(hours=480)).timestamp() * 1000)
    expected_market_end = int(end.timestamp() * 1000)
    expected_outcome_end = int((end + pd.Timedelta(hours=72)).timestamp() * 1000)
    assert calls["candles"] == [(expected_start, expected_outcome_end)]
    # candles need the indicator warmup; funding is only read from the first scan (Bitget serves ~90d)
    expected_funding_start = int((start - pd.Timedelta(hours=24)).timestamp() * 1000)
    assert calls["funding"] == [(expected_funding_start, expected_market_end)]
    assert calls["oi"] == [(expected_start, expected_market_end)]



def test_load_store_records_bitget_oi_coverage_as_unavailable_without_fallback(monkeypatch):
    import pandas as pd
    import tools.historical_replay as replay

    start = pd.Timestamp("2026-12-01T00:00:00Z")
    end = pd.Timestamp("2026-12-08T00:00:00Z")
    monkeypatch.setattr(replay, "DATA_SYMBOLS", ["ETH/USDT:USDT"])
    monkeypatch.setattr(replay, "INTERVALS", {"1h": "1h"})
    monkeypatch.setattr(replay, "WARMUP_HOURS", 1)
    monkeypatch.setattr(replay, "fetch_klines", lambda *args: pd.DataFrame())
    monkeypatch.setattr(replay, "fetch_funding", lambda *args, **kwargs: pd.DataFrame())

    def unavailable_oi(*args):
        raise RuntimeError("no_bitget_oi:ETH/USDT:USDT_in_requested_range")

    monkeypatch.setattr(replay, "fetch_oi", unavailable_oi)

    store = replay.load_store(start, end)

    assert store.oi["ETH/USDT:USDT"].empty
    assert store.oi_unavailable == {
        "ETH/USDT:USDT": "no_bitget_oi:ETH/USDT:USDT_in_requested_range"
    }
