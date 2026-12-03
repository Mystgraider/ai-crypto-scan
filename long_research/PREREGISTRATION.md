# LONG shadow forward collection: pre-registration (frozen before data)

Scope: LONG only. SHORT code and gates are not modified. LONG stays DISABLED in production
(`scanner.yml` keeps `LONG_SIGNALS_ENABLED=false`); it is enabled only inside the isolated
`long-shadow-forward` workflow, with no Telegram, clean state, and data written to branch
`forward-test/long-shadow-data` only.

## Why
Replay (Jul-Oct, 8 symbols) and live (Oct) show LONG TP3 12.5% vs a 14.3% breakeven at RR 6.0
(live realized R = -0.402/trade over 1,712 closed trades). No entry indicator survived a sealed
holdout; lift tracked the market regime (Sep +10.2pp, Oct -2.2pp). The October holdout of the
replay dataset is now burned, so any new claim needs NEW data.

## Hypotheses (tested only on data collected after this commit)
- H0 (null): LONG entries are no better than random; TP3 rate ~ 1/(1+RR).
- H1 (leading market regime): LONG is viable only when BTC 4H trend is up at signal time
  (BTC 4H EMA20 > EMA50 AND BTC 4H close > EMA20), computed offline from public BTC klines
  and joined by signal time. The scanner's lagging `btc_regime` label is NOT used.
- H2 (confirmatory only): `macd_hist_1h > 0 AND adx_1h >= 25`. It FAILED the replay holdout;
  it is included only to see whether the failure replicates. It cannot be adopted on its own.

## Evaluation rules (fixed now)
- Unit: LONG signals as logged (the scanner applies its 4h per-symbol cooldown). Outcome and
  money metric = realized_r from signals.csv, not a TP3/SL proxy.
- Minimum data: >= 4 calendar weeks AND >= 150 resolved gated signals AND >= 2 distinct market
  regimes (an up-trending and a non-up-trending stretch of BTC 4H).
- Accept a gate only if ALL hold: mean realized R > 0 for the gated set; TP3 rate above the
  breakeven for the gated set's median RR; lift vs the ungated LONG baseline > 0 with a
  symbol-day-clustered 95% CI lower bound > 0; positive lift in >= 5 of the symbols with
  n >= 10; median initial SL distance <= 1.05x baseline; no single symbol > 25% of signals.
- No threshold changes after seeing the data. If nothing passes: LONG stays disabled.
