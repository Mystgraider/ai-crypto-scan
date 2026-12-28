# Market-wide breadth monitor: pre-registration (frozen before any result)

Scope: research only. LONG ONLY. SHORT is FROZEN by owner instruction (2026-12-26): it is not modified, re-validated or re-tuned here, and no LONG finding is transferred to SHORT (they are separate strategies). No production code is changed. LONG stays disabled.

## Question
LONG and SHORT outcomes follow the direction of the whole market (replay monthly LONG TP3: 9.9/10.6/20.5/5.5%,
SHORT the mirror). The scanner's `btc_regime` label is lagging. Can a market-wide breadth measure
(computed only from closed candles of ~100 Bitget USDT-futures) anticipate the NEXT 24-72h market direction,
beyond what simple trend persistence already tells us?

## Data
Top 100 Bitget USDT-futures by 24h turnover (collected once; survivorship caveat: symbols listed after the window
have shorter history, handled by using only symbols that exist at each bar). 4H candles, ~372 days.

## Features (at each closed 4H bar t, no lookahead)
F1 breadth20 = share of symbols with close > EMA20(4H)      F2 breadth50 = share with close > EMA50(4H)
F3 adv24 = share with 24h (6-bar) return > 0                F4 med_ret24 = median 24h return across symbols
F5 btc_trend = BTC close > EMA50 and EMA20 > EMA50          F6 d_breadth50 = breadth50(t) - breadth50(t-6)
F7 dispersion = cross-sectional std of 24h returns          F8 btc_vol_pct = trailing percentile of BTC 7d realized vol

## Targets
Forward median return across symbols over the next 6 bars (24h) and 18 bars (72h); BTC forward return as secondary.

## Baselines (a feature must beat these to be worth adding)
B1 sign of trailing med_ret24 (momentum persistence)   B2 BTC trend state (F5)

## Splits (chronological, fixed now)
first 50% = discovery, next 25% = development, last 25% = sealed holdout (opened once).

## Metrics
Spearman IC with week-block bootstrap 95% CI; mean forward return by tercile of each feature; hit rate of sign.
Partial IC after controlling for trailing med_ret24.

## Decision rule
A feature "adds information" only if: IC has the same sign in discovery, development and holdout; the holdout CI excludes 0;
and the partial IC (controlling for B1) stays positive. If nothing passes, the answer is "breadth does not anticipate direction;
do not add it".

## Stage 2 (only if Stage 1 passes)
Freeze the regime rule (no tuning), then evaluate it on a 12-month Bitget replay of LONG signals ONLY (SHORT excluded) on sealed months.
Accept only if mean realized R > 0 for the conditioned set, lift vs unconditioned > 0 with a symbol-day clustered CI lower bound > 0,
and SL distance is not widened. Funding older than ~90 days is UNAVAILABLE on Bitget (explicit), never imputed.
