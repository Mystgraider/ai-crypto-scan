import importlib


def test_long_replay_warmup_covers_indicator_minimum(monkeypatch):
    monkeypatch.setenv("REPLAY_DIRECTION", "LONG")
    module = importlib.reload(importlib.import_module("tools.historical_replay"))

    assert module.REPLAY_DIRECTION == "LONG"
    assert module.WARMUP_HOURS >= 60 * 4
    assert min(module.WARMUP_HOURS // 4, 100) == 100


def test_short_replay_warmup_remains_unchanged(monkeypatch):
    monkeypatch.setenv("REPLAY_DIRECTION", "SHORT")
    module = importlib.reload(importlib.import_module("tools.historical_replay"))

    assert module.REPLAY_DIRECTION == "SHORT"
    assert module.WARMUP_HOURS == 120
