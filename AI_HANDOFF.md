# AI HANDOFF: ai-crypto-scan (read this FIRST, update it LAST)

Repo: github.com/Mystgraider/ai-crypto-scan. Owner replies in Taglish. Last updated: 2026-12-30.
A new AI session has NO memory of previous chats. Everything below is the only context you get.

## 0. Rules from the owner (never break)
- SHORT IS FROZEN (owner, 2026-12-26): do NOT modify, re-validate or re-tune SHORT until the owner says so. LONG and SHORT are SEPARATE strategies: never mirror thresholds or transfer findings between them. Shared replay tooling fixes (e.g. funding policy) are allowed only if they do not change SHORT strategy code.
- UPDATE 2026-12-30 (owner: "sige sa short tayo"): SHORT is unfrozen for MEASUREMENT ONLY (re-scoring recorded signals). Do not change SHORT strategy code, thresholds, SL/TP or gates without a new explicit ok.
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

- Market-breadth study (LONG-only scope; branch `research/market-breadth` @073eb48, run 52424840116, data `probe/breadth-data`: 100 Bitget symbols, 4H, 2025-12-22..2026-12-28, 0 gaps): Stage 1 NOT PASSED. Breadth20/50 have NEGATIVE IC with forward 24h/72h market return in discovery, development and holdout (-0.06..-0.23, mean-reversion, not momentum); sign hit rate ~0.51/0.55/0.51; non-overlapping IC unstable; BTC trend flips sign. Do NOT add breadth as a direction predictor. Only a descriptive concurrent link (monthly breadth50 vs LONG TP3: Jul .39/9.9%, Aug .56/10.6%, Sep .59/20.5%, Oct .32/5.5%, 4 points). Any slow-regime (e.g. 30d breadth) switch is a NEW hypothesis needing its own frozen pre-registration and multi-year data.
- NO FEES in code: all realized_r and backtests are gross. LONG median SL ~1.16% live -> 0.12% round-trip ~ 0.10R; net breakeven TP3 at RR 6 ~15.7% (gross 14.3%). Proving +EV at 3 signals/day needs ~700 trades (~8 months forward) -> use a 12-month Bitget replay with a fee model instead.

- LONG assessment (owner asked "should LONG change?", 2026-12-30): DO NOT change LONG entry indicators or stop yet. Change the MEASUREMENT: add a fee model to the replay and use a 12-month Bitget LONG replay (~1,000 signals at 3/day). "Profitable at 3 signals/day" is not supported by data yet. Remaining pre-registered ideas (none tested): (a) majors-only LONG (BTC/ETH/SOL), (b) top-3-per-day with a FROZEN rank rule, (c) slow regime switch (e.g. trailing 30d breadth; needs multi-year data), plus the contrarian hint from the breadth study ("bounce LONG" after market-wide weakness; exploratory only). Kill rule: if all fail the sealed holdout (net mean R > 0, CI lower bound > 0, SL not widened) keep LONG disabled and move effort to SHORT once the owner unfreezes it.
- Glossary used with the owner: "breadth" = share of ~100 coins above their EMA (market-wide participation, not just BTC); "fee tier" = Bitget taker/maker fee percentages (NOT a free tier). Unverified default to use if the owner gives none: taker 0.06% / maker 0.02% (state this assumption explicitly in results).

### Bugs / gaps on main (verified)
- `circuit_breaker_enabled: False`. 13 dead config keys (e.g. max_daily_losses, btc_rsi_long_ceil, funding_long_block_below, adx_min): real values are hardcoded in engines.
- main persists only 39 signal fields (no rsi_4h, adx_4h, MACD, ATR%, EMA); research branches persist 90.
- Only 4 of 52 test files read source; the rest are behavioral. 321 tests pass on main.

### Restored 2026-12-30 (dropped by commits 032158b/4687e0b; keep these)
- Tracker bug FIXED on main: PR #139 (`498a186`) replays 5m candles from entry. Before it, only the latest 1h candle was checked, so ALL live outcome figures recorded before 2026-12-27 (including the live LONG -0.402 and SHORT TP3 figures above) are unreliable.
- PR #140 (`6ce130c`): daily report no longer commits signals.csv. PR #141 (`f759642`): stats count from 2026-12-27T00:32:08Z. PR #118 is superseded by #139.
- LONG audit with fixed tracker (`research/long-audit-rescore`, run 52427888325): 1,845 closed, TP3 7.0%, avg R -0.332, -0.443 after 0.12% fee. CONFIRMED -0.57 and CONFIRMED_STRONG -0.41 were NOT better than ALLOWED -0.31 (live sample, 92% October).
- LONG v2 pre-registered 12-month Bitget test (`research/long-v2`, run 52433423881): 40 pairs, 0.12% fee, no funding. Discovery net R: pullback -0.079, breakout +0.015 (holdout -0.128), dip -0.127, strong pullback -0.014. NONE PASSED. This tested NEW entry rules, not the current production LONG.

 (measured by probe, branch `research/bitget-probe`, data `probe/bitget-data`)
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
2. ON HOLD (owner froze SHORT): re-validating SHORT on Bitget data. SHORT conclusions in section 3 remain provisional (Binance-based) and must not be changed now.
3. LONG only: breadth Stage 1 is DONE and FAILED (see section 3). Next: 12-month Bitget LONG replay with a fee model (need owner's Bitget fee tier), then a pre-registered LONG test (regime/majors-only/top-3-per-day) on Bitget data for the "strong confirmation / 4H not neutral" hypothesis. Expect no edge; keep LONG disabled unless it passes a sealed holdout AND mean realized R > 0.
4. Persist full telemetry (90 fields) in main's signals.csv (separate branch, no strategy change) so live data becomes usable.
5. Owner decisions pending: circuit breaker (off), dead config cleanup, whether to merge SHORT gate (PR #129) after forward data.

### Pending owner inputs (ask before acting)
- Bitget futures taker/maker fee (Profile -> Fee Rates) for the fee model.
- Permission to add a fee model (net R only) to the shared replay tooling; SHORT strategy code must stay untouched.
- Whether draft PR #138 (Bitget funding fix, shared replay tooling) may be merged into ChatGPT's branch; it was held back because SHORT is frozen and replay tooling is shared.
- Circuit breaker (currently off on main) and dead-config cleanup: owner decisions.
- Tokens: owner pastes classic PATs with admin scopes; each time, use only what is needed (push research branches, read runs) and ask to revoke. Ask for a fine-grained token (Contents: write, Actions: read/write) instead.

### Current focus (2026-12-30, supersedes the order above)
- LONG research STOPPED by owner decision; LONG stays disabled. Reopen only with several months of new data or a new pre-registered idea using different information (funding, OI).
- Now: re-score recorded SHORT signals with the fixed tracker, with 0.12% round-trip fee (`research/short-audit-rescore`). No strategy changes.

### SHORT re-score and loader bug (2026-12-30)
- BUG from PR #139 (fixed): for windows ending before now, Bitget omits the candle at `since`, so the tracker stops at a false gap; older open signals cannot advance and would be falsely EXPIRED from about 2027-01-03. Fixed by PR #142, squash-merged to main as `97791f3` with the owner's ok (2026-12-30), verified on real Bitget. VERIFIED live (run 52684909284, 2026-12-30): 331 active checked, 0 `incomplete candle history`, 0 fetch failures; 59 SL_HIT, 26 TP3_HIT, 14 EXPIRED. Run 52685299357 also succeeded but its log was not read (404).
- SHORT re-score with fixed loader (`research/short-audit-rescore`, run 52671705752): 6,373 closed (SL/TP3), 803 expired excluded, net after 0.12% fee +0.322R (day-cluster 95% CI 0.01..0.66), gross +0.394. Monthly net: Oct +0.47, Nov +0.44, Dec 0.00. Excluding the two best weeks: +0.18. No funding/slippage. Grade S lowest (+0.26).
- Verdict: positive over Oct-Nov, flat in December; not proven. No SHORT strategy code changed. First run (52666989464) is INVALID (December missing, loader bug).

### State at end of 2026-12-30 (read this for next steps)
- Stats from 2026-12-27 as of 13:17 Manila: SL 196, TP3 49, EXPIRED 3, still active 232. Too early to judge (SL resolves faster than TP3).
- Recommendation given to owner: change nothing for 1-2 weeks, paper trade SHORT only with a written selection rule; no real money yet.
- Offered, NOT yet approved: measure "first 3 SHORT signals per day" on the re-scored data (measurement only).
- On owner's "check": re-score SHORT on clean post-2026-12-27 data with 0.12% fee (`research/short-audit-rescore`).
- Inference, not tested: SHORT results may follow overall market direction.

### SHORT 4H RSI>=50 gate checked on Bitget (2026-12-30, run 52686769608) - NOT PASSED
- Pre-registered in `research_audit/GATE_PREREGISTRATION.md` (branch `research/short-audit-rescore`). Re-scored live signals Oct-Dec, 0.12% fee, floor unchanged.
- Allowed n=1043 net +0.561R (Oct +0.63, Nov +0.46, Dec +0.56); rejected n=5311 +0.280R (Oct +0.43, Nov +0.44, Dec -0.16). Difference +0.281R, day-cluster 95% CI -0.128..+0.692 -> fails criterion 1 only.
- First 3 per day with gate: +0.202R (n=190), about the same as without (+0.18R).
- Do not merge PR #129 on this. Re-check the same frozen rule on post-2026-12-30 signals (RSI can be computed after the fact; no code change needed). Owner asked only to test; nothing on main changed.

### Signal telemetry logging (2027-01-02, owner: "sige add mo then update handover")
- PR #143 (branch `feat/signal-telemetry`, commit `8610d18`) - OPEN, NOT merged; needs the owner's explicit "merge". Logging only: adds `rsi_4h`, `open_interest`, `volume_24h_usdt`, `spread_pct` to `storage/signals.csv` for new signals (new `storage/telemetry.py`). No selection/threshold/SL/TP change. 343 tests passed locally (ccxt stubbed).
- Field probe on real Bitget (run 53223869145, branch `research/telemetry-probe`): BTC/ETH/DOGE returned all three market fields. NOT verified: a live scanner run writing the new columns (only possible after merge).
- OI engine still reports `UNAVAILABLE` on all post-fix signals (related open PR #121); not changed here.
- Early post-fix SHORT reading (signals up to 2026-12-29 19:59 UTC, from main's signals.csv, 0.12% fee): 369 SL/TP3 closed, net -0.19R; by day +1.20 / -0.55 / -0.98; 19 expired excluded. Only 3 days: not a verdict, no strategy change.

## 7. Paste this at the start of a new session
"Read AI_HANDOFF.md in the repo Mystgraider/ai-crypto-scan (branch research/ai-handoff) and follow its rules. Summarize the current state in 10 lines, then continue with the next step. Do not push to main. I will give a fine-grained token only if needed and will revoke it after."

## 8. Before ending ANY session
Update sections 3, 5 and 6 with: what was done, commit hashes, run IDs, results (including negative ones), and what is still unverified. Never include secrets.
