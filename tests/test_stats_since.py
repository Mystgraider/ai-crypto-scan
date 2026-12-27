from pathlib import Path

from reports import analytics_engine
from reports.stats_window import signals_since

CUTOFF = "2026-12-27T00:32:08+00:00"


def _signal(timestamp):
    return {"timestamp": timestamp, "status": "OPEN", "grade": "A"}


def test_only_signals_from_the_cutoff_are_kept():
    old = _signal("2026-12-26T23:00:00+00:00")
    new = _signal("2026-12-27T00:47:00+00:00")
    # 08:40 Manila is 00:40 UTC, after the cutoff.
    local = _signal("2026-12-27T08:40:00+08:00")
    assert signals_since([old, new, local, _signal("")], CUTOFF) == [new, local]
    assert signals_since([old, new], None) == [old, new]


def test_analytics_window_is_opt_in(monkeypatch):
    rows = [_signal("2026-12-26T23:00:00+00:00"), _signal("2026-12-27T00:47:00+00:00")]
    monkeypatch.setattr(analytics_engine, "load_signals", lambda: rows)
    engine = analytics_engine.AnalyticsEngine()
    assert engine.compute(since=CUTOFF)["total_signals"] == 1
    assert engine.compute()["total_signals"] == 2


def test_replay_analytics_stand_in_accepts_the_same_arguments():
    source = (Path(__file__).resolve().parents[1] / "tools/historical_replay.py").read_text(encoding="utf-8")
    assert "def compute(self, since=None):" in source
