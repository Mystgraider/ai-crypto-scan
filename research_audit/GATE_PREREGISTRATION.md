# SHORT 4H RSI gate on Bitget (written 2026-12-30, before computing any gate result)

Gate, unchanged from research/short-gate-clean: allow only if RSI of the last CLOSED
4H candle >= 50. The floor will not be tuned.
Data: re-scored live SHORT signals since 2026-10-01 (run 52671705752), SL_HIT/TP3_HIT,
net R after 0.12% fee. Expired excluded. No funding.

PASS only if all hold:
1. net R (allowed) - net R (rejected) > 0, day-clustered bootstrap 95% lower bound > 0;
2. that difference is positive in each of October, November, December;
3. net R of allowed signals > 0.
Caveat: the gate was derived on Binance replay data that may overlap these dates.
