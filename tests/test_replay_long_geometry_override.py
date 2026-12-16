import json

import pytest

from config import CONFIG
from engines.risk_engine import RiskEngine
from tools import historical_replay as hr

G1 = {"sl_atr_mult": 1.5, "tp1_atr_mult": 3.75, "tp2_atr_mult": 6.0, "tp3_atr_mult": 9.0}


def test_unset_means_no_override(monkeypatch):
    monkeypatch.delenv("BACKTEST_LONG_GEOMETRY", raising=False)
    assert hr.long_geometry_overrides(True) == {}
    assert hr.long_geometry_overrides(False) == {}


def test_requires_long_replay_enabled(monkeypatch):
    monkeypatch.setenv("BACKTEST_LONG_GEOMETRY", json.dumps(G1))
    with pytest.raises(ValueError):
        hr.long_geometry_overrides(False)
    assert hr.long_geometry_overrides(True) == G1


@pytest.mark.parametrize("bad", [
    {**G1, "short_sl_atr_mult": 3.0},                      # SHORT key must be rejected
    {"short_sl_atr_mult": 3.0, **{k: v for k, v in G1.items() if k != "sl_atr_mult"}},
    {k: v for k, v in G1.items() if k != "tp3_atr_mult"},   # incomplete ladder
    {**G1, "tp2_atr_mult": 3.0},                            # non-monotonic TPs
    {**G1, "sl_atr_mult": 0},
    {**G1, "sl_atr_mult": -1},
])
def test_rejects_unsafe_overrides(monkeypatch, bad):
    monkeypatch.setenv("BACKTEST_LONG_GEOMETRY", json.dumps(bad))
    with pytest.raises(ValueError):
        hr.long_geometry_overrides(True)


def test_override_changes_long_levels_but_never_short(monkeypatch):
    eng = RiskEngine()
    short_before = eng.calculate("SHORT", 100.0, 1.0)
    long_before = eng.calculate("LONG", 100.0, 1.0)
    for k, v in G1.items():
        monkeypatch.setitem(CONFIG, k, v)
    long_after = eng.calculate("LONG", 100.0, 1.0)
    assert long_after["sl"] == pytest.approx(98.5) and long_after["tp3"] == pytest.approx(109.0)
    assert long_after != long_before
    assert eng.calculate("SHORT", 100.0, 1.0) == short_before


def test_rr_is_preserved_by_the_planned_geometries():
    for sl, tp1, tp2, tp3 in [(1.0, 2.5, 4.0, 6.0), (1.5, 3.75, 6.0, 9.0), (2.0, 5.0, 8.0, 12.0)]:
        assert tp1 / sl == pytest.approx(2.5) and tp2 / sl == pytest.approx(4.0) and tp3 / sl == pytest.approx(6.0)
