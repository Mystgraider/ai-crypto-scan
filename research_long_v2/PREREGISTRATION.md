# LONG v2 pre-registration (2026-12-29, written before any result)

Data: Bitget USDT perpetual 1h candles, last 365 days. Universe: 40 highest 24h
quote-volume crypto pairs today (survivorship bias: flatters LONG). 4H values are
resampled from 1h and only used once the 4H candle has closed.

Entry at the next 1h open. Single SL and TP, no breakeven move. SL is assumed hit
first when one candle touches both. Exit at close after 72h. One open trade per
symbol per hypothesis. Cost 0.12% round trip; funding not included.

All need the coin in a 4H uptrend (close > EMA50 and EMA20 > EMA50) and BTC too.

- H1 pullback: 1h low <= EMA20, close > EMA20, close > open, RSI 40-60.
  SL = 10-bar low - 0.1 ATR, skipped if risk > 3 ATR. TP 2R.
- H2 breakout: close > prior 48-bar high, volume > 1.5x 20-bar mean. SL 2 ATR, TP 2R.
- H3 dip: RSI crosses back above 30. SL 2 ATR, TP 1.5R.
- H4 strong pullback: H1 and coin 7-day return > BTC 7-day return.

Split by entry time: discovery = first 8 months, holdout = last 4 months.
Discovery pass: n >= 150, mean net R > 0, positive in at least half of the months.
Holdout is computed only for discovery survivors. Final pass: mean net R > 0 and
day-clustered bootstrap 95% lower bound > 0. Failing all four is a valid result.
No parameter changes after seeing results.

## Deviation after the first run (52432333045)
The universe filter let stock and commodity tokens in, against "crypto pairs". They are now
excluded by Bitget's isRwa flag. No rule or parameter changed. Results of the first run had
been seen, including the H2 holdout.
