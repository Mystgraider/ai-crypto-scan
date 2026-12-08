import pandas as pd
from engines.long_gate import evaluate_long_setup

def _frames():
    h1 = pd.DataFrame([
        {"close":100,"ema_20":99,"ema_50":97,"atr":2,"rsi":52,"macd_hist":-0.2,"adx":28},
        {"close":98,"ema_20":99,"ema_50":97,"atr":2,"rsi":50,"macd_hist":0.1,"adx":27},
        {"close":101,"ema_20":100,"ema_50":97,"atr":2,"rsi":56,"macd_hist":0.4,"adx":29},
        {"close":101.2,"ema_20":100.2,"ema_50":97.2,"atr":2,"rsi":56,"macd_hist":0.45,"adx":29},
    ])
    h4 = pd.DataFrame([
        {"close":99,"ema_20":98,"ema_50":96,"rsi":60},
        {"close":101,"ema_20":99,"ema_50":97,"rsi":62},
        {"close":101.5,"ema_20":99.5,"ema_50":97.5,"rsi":63},
    ])
    m15 = pd.DataFrame([
        {"close":99,"ema_20":100,"ema_50":98,"macd_hist":-0.1,"adx":22},
        {"close":98.5,"ema_20":99.5,"ema_50":98,"macd_hist":0.0,"adx":22},
        {"close":100.5,"ema_20":100,"ema_50":98.5,"macd_hist":0.2,"adx":24},
        {"close":101,"ema_20":100.2,"ema_50":98.7,"macd_hist":0.25,"adx":24},
    ])
    return h1, h4, m15

def test_long_pullback_reclaim_passes_with_stage1_and_stage2_is_optional():
    h1,h4,m15 = _frames()
    result = evaluate_long_setup(h1,h4,m15,101.0,rrce_stage1={"passed":True,"position_pct":45},rrce_stage2={"passed":False,"reason":"pool_not_swept"})
    assert result["valid"] is True
    assert result["setup"] == "LONG_PULLBACK_RECLAIM"
    assert result["metrics"]["rrce_stage2_reason"] == "pool_not_swept"

def test_long_pullback_reclaim_requires_rrce_stage1_by_default():
    h1,h4,m15 = _frames()
    result = evaluate_long_setup(h1,h4,m15,101.0,rrce_stage1={"passed":False,"position_pct":78},rrce_stage2={"passed":True})
    assert result["valid"] is False
    assert result["checks"]["rrce_stage1_alignment"] is False

def test_long_pullback_reclaim_can_require_stage2_explicitly():
    h1,h4,m15 = _frames()
    result = evaluate_long_setup(h1,h4,m15,101.0,rrce_stage1={"passed":True},rrce_stage2={"passed":False},require_rrce_stage2=True)
    assert result["valid"] is False

def test_long_pullback_reclaim_rejects_chasing_and_uses_closed_candles():
    h1,h4,m15 = _frames()
    h1.loc[h1.index[-1],["close","rsi","adx"]] = [150,99,1]
    result = evaluate_long_setup(h1,h4,m15,101.0,rrce_stage1={"passed":True})
    assert result["valid"] is True
    rejected = evaluate_long_setup(h1,h4,m15,110.0,rrce_stage1={"passed":True})
    assert rejected["valid"] is False
    assert rejected["checks"]["live_not_chasing"] is False
