import pandas as pd
import pytest
from engines.long_strategy_lab import evaluate_long_strategy


def frames():
    rows=[]
    for i in range(31):
        x=100+i*.2
        rows.append({"open":x-.1,"high":x+.1,"low":x-.3,"close":x,"ema_20":x-1,"atr":1.,"rsi":58.,"roc":1.2,"macd_hist":.15})
    rows[-2].update({"open":108.,"high":111.,"low":107.8,"close":110.})
    h1=pd.DataFrame(rows)
    h4=pd.DataFrame([{"close":100+i,"ema_20":99+i,"ema_50":97+i} for i in range(10)])
    return h1,h4


def test_donchian_breakout_passes():
    h1,h4=frames()
    result=evaluate_long_strategy(h1,h4,110.,strategy="donchian_momentum")
    assert result["valid"] is True
    assert result["checks"]["20_bar_close_breakout"] is True


def test_forming_candle_is_excluded():
    h1,h4=frames()
    a=evaluate_long_strategy(h1,h4,110.,strategy="donchian_momentum")
    h1.loc[h1.index[-1],"close"]=99999.
    h1.loc[h1.index[-1],"high"]=100000.
    b=evaluate_long_strategy(h1,h4,110.,strategy="donchian_momentum")
    assert a["checks"]==b["checks"]


def test_non_bullish_4h_regime_blocks():
    h1,h4=frames()
    h4.loc[h4.index[-2],"ema_20"]=1.
    result=evaluate_long_strategy(h1,h4,110.,strategy="donchian_momentum")
    assert result["valid"] is False
    assert result["checks"]["4h_bullish_regime"] is False


def test_breakout_retest_profile_returns_structured_result():
    h1,h4=frames()
    result=evaluate_long_strategy(h1,h4,110.,strategy="breakout_retest")
    assert result["setup"]=="BREAKOUT_RETEST"
    assert "breakout_retest_reclaim" in result["checks"]


def test_invalid_strategy_raises():
    h1,h4=frames()
    with pytest.raises(ValueError,match="unsupported_long_strategy"):
        evaluate_long_strategy(h1,h4,110.,strategy="unknown")
