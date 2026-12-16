# LONG stop-width experiment: pre-registration (frozen before any result)

Scope: LONG only. SHORT keys/code untouched; override accepts ONLY sl_atr_mult / tp1..tp3_atr_mult.
Production code and `scanner.yml` are unchanged. Research replay only.

## Question
LONG uses SL = 1.0 x ATR(1H) (SHORT uses 2.0 x ATR). Do LONG stop-outs come from a stop that is too tight
for 1H noise, or from entries with no directional edge?

## Design
Same entries for every geometry (anchor fixed at 2026-11-17T03:00:00Z, same 12 x 10-day windows as the
original LONG replay run 44008215684, which is geometry G0). Risk/reward ratios are preserved, only the stop width changes:
- G0 (current, existing data): SL 1.0, TP 2.5 / 4.0 / 6.0 ATR
- G1: SL 1.5, TP 3.75 / 6.0 / 9.0 ATR
- G2: SL 2.0, TP 5.0 / 8.0 / 12.0 ATR

## Reference (random-walk fair game)
With RR preserved, a driftless walk gives TP3 probability ~ 1/(1+6) = 14.3% for every geometry, so
E[R] ~ 0 minus costs. A geometry only matters if it moves results away from this benchmark, which would
indicate noise stop-outs or time-expiry effects, not a trading edge.

## Metrics (fixed now)
Unit = LONG signals after the 4h per-symbol cooldown. E[R] proxy: TP3 -> +planned RR, SL -> -1, EXPIRED -> 0
(partial exits are not modeled). Report per month (Jul, Aug, Sep, Oct) and pooled, plus EXPIRED share.

## Decision rule
A geometry is considered better than G0 only if ALL hold: pooled E[R] > 0; E[R] > G0 in >= 3 of 4 months;
symbol-day-clustered 95% CI of (E[R] - E[R]_G0) has lower bound > 0; entries are verified identical to G0
(same symbol/replay_time keys). Otherwise: geometry is NOT the fix and the LONG stop stays unchanged.
No post-hoc geometries are added after seeing results.
