# AI HANDOFF: ai-crypto-scan (read this FIRST, update it LAST)

Repo: github.com/Mystgraider/ai-crypto-scan. Owner replies in Taglish. Last updated: 2026-12-29.
A new AI session has NO memory of previous chats. Everything below is the only context you get.

## 0. Rules from the owner (never break)
- NEVER push to / merge into `main` without an explicit "ok" for that exact action. Research happens on `research/*` branches.
- LONG stays DISABLED in production (`LONG_SIGNALS_ENABLED=false` in scanner.yml). Do not enable it.
- Do not change SL/TP geometry, risk engine, position sizing, leverage, RRCE architecture, or the production circuit breaker unless a defect is proven with evidence.
- Do not fabricate numbers, test results, run IDs, or file changes. Say "not verified" when it is not.
- Fix only what is broken; no unrequested extras. Be honest if a result is negative ("no validated improvement" is an acceptable outcome).
- SECRETS: never write a token into any file, commit, memory, or log. Tokens pasted in chat are classic PATs with admin scopes. Always tell the owner to revoke them afterwards and to use a fine-grained token limited to this repo (Contents: write, Actions: read/write).

## 1. Environment facts
- The sandbox CANNOT reach Binance, Bitget, Telegram or blob storage (HTTP 000). GitHub (git clone) and PyPI work. The sandbox also RESETS between sessions (files vanish): re-clone.
- Unauthenticated GitHub API is rate-limited (60/h). Job logs and artifact ZIPs cannot be downloaded from the sandbox (redirect to blocked blob host).
- Workaround used throughout ("fetch workflow"): branch `research/fetch-offset-artifacts` has a push-triggered workflow that downloads run artifacts INSIDE GitHub and commits them to that branch; then `git clone` it (sparse). Another pattern: workflows publish small result files to a data branch (e.g. `probe/bitget-data`).
- Cron only fires from the default branch, and `workflow_dispatch` needs the file on default. Research workflows therefore use `push` triggers filtered by `paths:` on a request JSON file. Live scanner cron is `*/5` but real gaps are ~3.5 h (GitHub throttling).
- Live scanner (`scanner.yml` on main) uses Bitget via ccxt. Replay/backtest originally used Binance (data.binance.vision); ChatGPT's branch migrated it to Bitget (see section 4).

## 2. Methodology the owner accepts
Pre-register hypotheses, then chronological DISCOVERY -> DEVELOPMENT -> sealed HOLDOUT (open holdout once, only for survivors). Frozen thresholds (median cuts from discovery). Apply the production 4h per-symbol cooldown. Cluster uncertainty by symbol-day (bootstrap). Report SL distance (no widening), per-symbol consistency, absolute viability (breakeven TP3 = 1/(1+RR)), and expectancy from `realized_r`. Rows at 5-min cadence are NOT independent (19,765 rows ~ 952 signals).

## 3. Findings so far
### SHORT (validated on BINANCE data; must be re-validated on Bitget)
- Candidate on `research/short-gate-clean` @744115d: `short_rsi_4h_floor: 50.0` (closed-candle 4H RSI >= 50, `engines/short_gate.py`, fail-closed). Draft PR #129 -> main. Not merged.
- Replay (Binance, 4 windows, 8 majors, cooldown sample 813 resolved): holdout 39.0% vs 29.6% TP3 (cluster CI lower bound ~+0.2pp), +2.4..+9.4pp in all windows, OR 2.47 after controlling 1H RSI/ADX, SL not widened (median 1.29% vs 1.33%). Realistic effect +3..+5pp. 4H RSI is a proxy for RRCE Stage 1 "premium" (Spearman 0.73).
- Rejected: ADX<20 (unstable, flips by week), ATR, EMA20 distance, MACD, Stoch, %B, rel_volume, BTC BEAR_CAUTION. ADX hard gate already removed on research branches.
- Gated forward test (live path): 779 `short_rsi_4h_floor` rejections in 55 scans; 6 signals (2 SL, 4 open at last read).
- Regime dominates outcomes: live ungated SHORT TP3 62.9% Nov 9-14, then 1 TP3 vs 152 SL since Nov 15.

### LONG (no edge found)
- Baseline replay (Binance, Jul-Oct, 3,156 resolved): 12.5% TP3 vs 14.3% breakeven (RR 6). Live realized R = -0.402/trade over 1,712 closed trades. Indistinguishable from random entries.
- LONG moves with the market (monthly TP3: 9.9, 10.6, 20.5, 5.5%); SHORT is the mirror. `btc_regime` label is lagging and useless as a LONG filter.
- Entry gates: none passed a sealed holdout. `macd_hist_1h>0 & adx_1h>=25` failed (Oct 3.4% vs 5.5%).
- ChatGPT `long_regime_v2` (RSI 60-65, EMA gap, ATR, %B bands): 53% in-sample, 0 TP3 in 34 out-of-sample signals. ChatGPT pullback gate (`research/long-rrce-reclaim-v2`, 13 conditions) fires ~5 signals per 3 months (vacuous). Their "30-day LONG holdout" never enabled LONG (0 LONG rows).
- Stop-width experiment (`research/long-geometry` @5c24d48, run 49908181818): SL 1.0/1.5/2.0 ATR with RR preserved -> E[R] -0.134 / -0.288 / -0.384; wider is worse in every month. Geometry is not the fix. LONG SL=1.0 ATR vs SHORT 2.0 ATR is the design asymmetry.
- Shadow collection (`research/long-shadow-forward`, data `forward-test/long-shadow-data`): 0 signals, BTC filter (EXTREME_BEAR, RSI 10-12) blocked everything. Pre-registration in `long_research/PREREGISTRATION.md` (H1 = BTC 4H uptrend filter, forward data only; >=4 weeks, >=150 resolved gated signals).
- Bitget strict-confirmation LONG replay (60d, 9 majors): 52 signals, TP3 5 / SL 39 / BE 6 (11.4%). Hypotheses only (n tiny): 4H NEUTRAL 0/20; status ALLOWED 1/37; CONFIRMED+STRONG 4/15.

### Bugs / gaps on main (verified)
- `circuit_breaker_enabled: False`. 13 dead config keys (e.g. max_daily_losses, btc_rsi_long_ceil, funding_long_block_below, adx_min): real values are hardcoded in engines.
- main persists only 39 signal fields (no rsi_4h, adx_4h, MACD, ATR%, EMA); research branches persist 90.
- Only 4 of 52 test files read source; the rest are behavioral. 321 tests pass on main.

### Signal tracker bug (found and fixed 2026-12-27)
- Before the fix the tracker checked only the latest 1h candle. Median gap between completed scans since Oct 1 was 5.3h (p90 8.8h, max 25.3h; from `scan_debug_log.jsonl`), so SL/TP touches were missed. Pre-entry prices in that candle could also close a signal (132 SL_HIT rows closed within 1 minute).
- **All live outcome figures recorded before the fix (including SHORT TP3 rates and LONG realized R in this file) are unreliable.** Re-check them on post-merge data. Already-closed rows were not recomputed.
- Fixed by PR #139, squash-merged to main as `498a186` with the owner's ok: replays 5m candles from the first one after entry.
- CI `verify` passed on the PR; 335 tests passed locally with an empty `ccxt` stub. NOT verified against live Bitget data.
- State race: the daily report only reads, but its save step could commit a stale `signals.csv` over newer scanner rows (reproduced in a local simulation; no `update signal statuses` commit found in recent history). Fixed by PR #140, squash-merged to main with the owner's ok (2026-12-27).

### LONG audit with fixed tracker (2026-12-29, branch `research/long-audit-rescore`, run 52427888325)
- 1,861 recorded LONG signals re-scored on Bitget 5m candles: 1,845 closed (TP3 130, SL 1,715), 11 expired, 5 BadSymbol.
- TP3 7.0%, TP1 24.4%, avg R -0.332; -0.443 after an assumed 0.12% round-trip fee (no funding/slippage).
- Grades do not separate outcomes (avg R: A -0.22, S -0.35, B -0.40, C -0.36). RRCE-contract sample is only 12. 92% of the sample is from October 2026.
- Conclusion: no edge; keep LONG disabled. This supersedes the older live LONG figure above.

### LONG v2 pre-registered backtest (2026-12-29, branch `research/long-v2`, run 52433423881)
- 365d Bitget 1h, 40 crypto pairs, cost 0.12%, no funding; survivorship bias favours LONG. Rules in `research_long_v2/PREREGISTRATION.md`.
- Discovery net R: H1 pullback -0.079, H2 breakout +0.015, H3 dip -0.127, H4 strong pullback -0.014. Only H2 reached holdout: -0.128 (0/5 months positive). NONE PASSED.
- First run (52432333045) wrongly included stock/commodity tokens; same verdict.
- The holdout has now been seen for H2; a new LONG idea needs fresh data.

## 4. Bitget data (measured by probe, branch `research/bitget-probe`, data `probe/bitget-data`)
- Candles 5m/4H: >= 365 days, 0 gaps even on illiquid symbols. Funding history: ONLY ~90 days; some symbols have 4h funding interval. OI history: ~24-30 rows (effectively none).
- Root cause of ChatGPT's replay errors (`bitget_funding:*_starts_after_requested_range`): replay asked for funding over the 20-day LONG warmup (~115 days old).
- Fix: branch `research/bitget-funding-fix` (draft PR #138 -> `research/bitget-only-long-sandbox-v2-dec14`): funding requested from first scan; `BACKTEST_FUNDING_POLICY=partial|strict`; shortfall recorded as UNAVAILABLE in `metadata.funding_coverage`, never imputed. 387 tests pass. Verified on real Bitget (run 51695089036).
- Windows older than ~90 days have no funding (explicit UNAVAILABLE).

## 5. Branch / run index
- `research/short-gate-clean` (SHORT gate + tools), `research/short-gate-forward-test`, data `forward-test/short-gate-data`
- `research/long-replay` (opt-in `BACKTEST_ALLOW_LONG=1`), `research/long-geometry`, `research/long-shadow-forward`
- ChatGPT: `research/bitget-only-long-sandbox-v2-dec14`, `research/long-rrce-reclaim-v2`, `research/enable-30d-offset60-workflow`
- Artifact helper: `research/fetch-offset-artifacts`
- Binance LONG replay chunks (G0): fetch branch, `replay-artifacts/long-research/run-44008215684`; geometry: `replay-artifacts/long-geometry/run-49908181818`

## 6. Next steps (in order)
1. Owner reviews/merges PR #138 into ChatGPT's branch (NOT main).
2. Re-run SHORT validation on Bitget data (same pre-registered protocol); compare with the Binance result. SHORT conclusions are provisional until then.
3. Pre-registered LONG test on Bitget data for the "strong confirmation / 4H not neutral" hypothesis. Expect no edge; keep LONG disabled unless it passes a sealed holdout AND mean realized R > 0.
4. Persist full telemetry (90 fields) in main's signals.csv (separate branch, no strategy change) so live data becomes usable.
5. Owner decisions pending: circuit breaker (off), dead config cleanup, whether to merge SHORT gate (PR #129) after forward data.

6. (2026-12-27) Check the first scanner runs after `498a186` for `candle fetch failed` / `incomplete candle history`. Count stats only from signals created after the merge.
7. Done: daily report state fix (PR #140). PR #118 is superseded by #139 and can be closed.

8. (2026-12-27) Owner wants stats counted only from the tracker fix (2026-12-27T00:32:08Z). Merged as PR #141 with the owner's ok (reporting only; confidence/sizing win rate unchanged). `tools/historical_replay.py` ReplayAnalytics must keep the same `compute` signature; the PR's replay run was still in progress at merge time (check the latest Historical Backtest run on that branch). First post-fix run 52033340958: success, no candle fetch errors, 8 SL_HIT, 4 OPEN_TP1, 21 new signals; not checked against exchange charts.

## 7. Paste this at the start of a new session
"Read AI_HANDOFF.md in the repo Mystgraider/ai-crypto-scan (branch research/ai-handoff) and follow its rules. Summarize the current state in 10 lines, then continue with the next step. Do not push to main. I will give a fine-grained token only if needed and will revoke it after."

## 8. Before ending ANY session
Update sections 3, 5 and 6 with: what was done, commit hashes, run IDs, results (including negative ones), and what is still unverified. Never include secrets.
