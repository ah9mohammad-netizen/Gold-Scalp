# XAU/USD breakout/retest research — Round 6: low-DOF refinements (struct stop, spread rule, triple combo, breakeven) + descriptive tails

Date: 2026-12-15 (UTC). Protocol: `protocol_round6.json` (SHA-256 `7e8a280e…`, file), canonical `634d391f…`, written and hashed **2026-12-15T08:16:50Z BEFORE any round-6 variant was scored** (freeze lineage in `protocol_freeze_log.txt`). Engine: `r6_engine.py` = `r5_engine.py` + struct stop, breakeven, atr_cap, time_stop. **Port check passed trade-for-trade** for all 10 carried variants before new scoring (`results/round6_port_verification.json`). Dukascopy 1m OTC proxy data only. No credentials, accounts, orders or paper bot were used.

**One-line status: NO round-6 variant met the predeclared promotion rule. The Round-5 leader `TIME_EXCLUDE_0004_ATR2.0` remains the leading candidate, unchanged. The research search this protocol opened is now closed: three new hypotheses fail on the train partition and the one that is 'not worse' (triple combo) is strictly dominated by the leader. Recommendation: freeze research, move to the prospective paper ledger.**

## 1. Bottom line

1. **Leader unchanged.** `TIME_EXCLUDE_0004_ATR2.0` — min total R **+11.19R** across the 12-cell stress grid (base +13.33R, mean +1.33R, 80% wins, maxDD −1.07R, n=10/7 sessions, CI [+0.45, +1.93], MC P=0.998, stress-MC 0.999, DSR 0.788/0.653). Identical to Round 5 — the engine port reproduces all carried variants exactly.
2. **Round-6 new hypotheses all fail to promote:**
   - **H3 `TIME_EXCLUDE_0004_ATR2.0_DRIFT`** (three predeclared filters stacked): min **+8.85R** — second overall but 2.3R BELOW the leader → fails promotion condition 1. Mechanism: the 4h-drift rule removes exactly the two "flip" trades that give the leader its margin (Nov 17 z18 buy +1.888R, Nov 24 z25 sell +1.960R — both drift-misaligned). Nothing added.
   - **H4 `..._BREAKEVEN_1R`**: min **+3.91R**, base +8.24R (vs 13.33) — worse. Mechanism: breakeven stop cuts two target-bound winners to ≈0R (Nov 11 z13 from +1.934 to −0.066 stop_be; Nov 25 z27 from +1.978 to −0.022 stop_be) and opens one extra trade (−1.095R).
   - **H2 `SPREAD_EXCLUDE_0.60`**: identical by construction to the carried FILTER_SPREAD_0.60 (min +0.18R). The informative check: the spread rule removes only **1 of the 3** early-hour losers the hour ban removes (spreads at the other two were 0.385 and 0.540 < 0.60). **The 00–03 UTC ban is NOT a rollover-spread proxy** — it removes more, and different, trades than the spread filter.
   - **H1 `STRUCT_STOP_2.0`** (stop at retest-phase extreme, target 2× stop): min **−6.25R**, base −2.84R, n=13, 30.8% wins — the worst variant scored this round. Retest-phase extremes on the 1m midpoint sequence average 11.30 USD/oz of risk (up to 47.7), far wider than the fixed $5 or the ATR stop; most stops still get hit. Fails eligibility (maxDD −6.67R < −5.0R).
3. **Two report-only descriptive checks (not eligible for promotion):** ATR stop cap at 8.0 USD/oz affects exactly one trade (Nov 25 z27: 13.418→8.0, R 1.9776→1.9625): total 13.32 vs 13.33 — **negligible**; a 30-minute time stop is **worse** (total 10.15 vs 13.33 — three trades hit the time stop: +1.29, −0.20, −0.37). Neither is worth pursuing.
4. **Report-only partitions (not used for selection).** Validation: drift combo −0.25R/3, breakeven −2.30R/4, leader −1.30R/4 (unchanged from round 5), STRUCT +2.75R/6. Explore: drift combo +1.94R/1, breakeven +1.90R/3, STRUCT −3.48R/9. Dec 15 partial: leader & combo & breakeven 0 trades; INCUMBENT/STRUCT/SPREAD −1.06/−1.07R. All mixed — consistent with "no signal at n≈10".
5. **Promotion rule evaluation:** no variant satisfies all five conditions → `promoted_this_round: []`; `decision_round6.json`. The frozen tracking set is unchanged from Round 5's (the four round-6 hypotheses are recorded as scored-and-rejected; the triple combo as a scored runner-up).

## 2. Design (predeclared in `protocol_round6.json`, hashed 08:16:50Z)

- **Partitions and data unchanged.** Train extended = Nov 11/17/19/20/23/24/25/26/27/30 (selection ONLY). Validation Dec 1–4; Explore Dec 7–11,14 (known, not pristine); Prospective Dec 15 (partial, 00:00–07:38Z). Same price files as Round 5; no new fetch.
- **Variants scored (11):** the 7 carried round-5 variants (INCUMBENT, TIME_EXCLUDE_0004, TIME_EXCLUDE_0004_ATR2.0, ATR_STOP_2.0, DIR_4H_DRIFT, TIME_EXCLUDE_0004_DRIFT, FILTER_SPREAD_0.60) + 4 new: STRUCT_STOP_2.0, SPREAD_EXCLUDE_0.60, TIME_EXCLUDE_0004_ATR2.0_DRIFT, TIME_EXCLUDE_0004_ATR2.0_BREAKEVEN_1R.
- **Definitions of the new variants (verbatim from protocol):**
  - `sl_mode=struct`: stop level = retest-phase extreme on 1m midpoints from the break bar (inclusive) through the fire bar (inclusive) — min low for buys, max high for sells; stop distance = |entry − level| after standard adverse slip; target = 2.0 × stop distance; R = net USD/oz / stop distance.
  - `spread_max=0.60`: entry-bar (ask open − bid open) > 0.60 → suppressed `filtered_spread` (identical rule to FILTER_SPREAD_0.60).
  - triple combo = hour ban 00–03 UTC ∪ ATR2.0 stop ∪ 4h drift alignment.
  - `breakeven_at_R=1.0`: once favourable excursion ≥ 1.0 × stop distance, stop moves to entry (costs excluded); stop-first ambiguity applies on the trigger bar; later touch at entry → `stop_be` with R ≈ −fee/sl.
  - Report-only H5/A: ATR stop capped at 8.0; H5/B: 30-minute fixed time stop (close at the 30-min bar if neither stop nor target hit).
- **Promotion rule (all five required, train only):** (1) min total R ≥ leader's + 1.0R; (2) excl-best > 0; (3) CI upper > 0; (4) MC P ≥ leader's + 5pp; (5) eligible and predeclared, mechanism not a single-trade flip.

## 3. Extended-train ranking (11 variants; base = base costs / fixed fill / no latency)

| Rank | Variant | min R (12 cells) | mean R | n | Total R | Mean R | Win% | MaxDD R | excl-best | Sessions (+) | Boot 95% CI mean | Eligible |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| 1 | **TIME_EXCLUDE_0004_ATR2.0** (leader, unchanged) | **+11.19** | +13.72 | 10 | +13.33 | +1.33 | 80.0 | −1.07 | +7.60 | 7 (6) | [+0.45, +1.93] | yes |
| 2 | TIME_EXCLUDE_0004_ATR2.0_DRIFT (H3) | +8.85 | +10.97 | 8 | +9.49 | +1.19 | 75.0 | −1.07 | +3.75 | 5 (4) | [+0.15, +1.93] | yes |
| 3 | ATR_STOP_2.0 | +6.76 | +10.36 | 13 | +10.18 | +0.78 | 61.5 | −2.12 | +4.44 | 7 (6) | [+0.19, +1.36] | yes |
| 4 | DIR_4H_DRIFT | +4.85 | +6.95 | 8 | +9.52 | +1.19 | 75.0 | −1.06 | +3.70 | 5 (4) | [+0.14, +1.94] | yes |
| 4 | TIME_EXCLUDE_0004_DRIFT | +4.85 | +6.95 | 8 | +9.52 | +1.19 | 75.0 | −1.06 | +3.70 | 5 (4) | [+0.14, +1.94] | yes |
| 6 | TIME_EXCLUDE_0004_ATR2.0_BREAKEVEN_1R (H4) | +3.91 | +6.43 | 11 | +8.24 | +0.75 | 54.5 | −1.16 | +5.60 | 7 (5) | [−0.00, +1.51] | yes |
| 7 | TIME_EXCLUDE_0004 | +2.24 | +4.60 | 10 | +7.40 | +0.74 | 60.0 | −2.12 | +1.58 | 7 (4) | [−0.31, +1.61] | yes |
| 8 | FILTER_SPREAD_0.60 | +0.18 | +4.32 | 12 | +5.28 | +0.44 | 50.0 | −2.48 | −0.54 | 7 (4) | [−0.51, +1.30] | yes |
| 8 | SPREAD_EXCLUDE_0.60 (H2) | +0.18 | +4.32 | 12 | +5.28 | +0.44 | 50.0 | −2.48 | −0.54 | 7 (4) | [−0.51, +1.30] | yes |
| 10 | INCUMBENT | −1.85 | +0.97 | 13 | +4.22 | +0.32 | 46.2 | −3.54 | −1.60 | 7 (4) | [−0.56, +1.14] | yes |
| 11 | STRUCT_STOP_2.0 (H1) | −6.25 | −3.65 | 13 | −2.84 | −0.22 | 30.8 | −6.67 | −5.60 | 5 (2) | [−0.91, +0.50] | **no** (maxDD) |

- Full 12-cell matrices: `stress_matrix_exttrain.csv`; per-session: `session_results_exttrain.csv`; trade diffs vs leader: `trade_diffs_vs_leader_round6.json`.
- **H3 mechanism (why the combo cannot beat the leader).** Its 8 trades are exactly the leader's 10 minus Nov 17 z18 buy (+1.888R) and Nov 24 z25 sell (+1.960R) — the two trades the ATR stop flips positive. Both are removed as `filtered_drift`. So the drift filter discards exactly the trades that created the leader's margin: combo base +9.49R vs 13.33R.
- **H4 mechanism.** Breakeven-after-1R: Nov 11 z13 sell went from +1.934R (target at 17:51) to −0.066R (`stop_be` at 15:33); Nov 25 z27 from +1.978R to −0.022R (`stop_be` at 14:01); one new trade appears (Nov 11 z14 sell 16:42, −1.095R) because the earlier exit freed the slot. Winners give back more than the losses saved.
- **H1 mechanism.** Structural stop distances (entry to retest-phase extreme) on train: 2.29, 2.49, 2.58, 4.41, 5.63, 5.75, 8.22, 8.26, 12.99, 15.14, 15.61, 15.82, 47.70 USD/oz — mean 11.30. Wide risk per trade; 9 of 13 stop out; total −2.84R. The fixed-$5 / ATR-2.0 distances were better calibrated to the retest noise.
- **H2 mechanism.** SPREAD_EXCLUDE_0.60 == FILTER_SPREAD_0.60 by construction (same rule). Against the hour ban: the spread rule removes Nov 19 z20 (spread 0.652) but keeps Nov 17 z20 (0.385) and Nov 30 z19 (0.540) — both losers → it removes only 1 of the 3 losers the hour ban removes. The hour rule is therefore not a simple spread proxy; it works because those three specific early-hour trades lost.

## 4. Monte Carlo layer (session-clustered bootstrap, B=5000, all 10 sessions incl. zero-trade)

| Variant | P(total R>0) | total R p05 | p50 | p95 | P(excl-best>0) | Stress MC P(>0) |
|---|---:|---:|---:|---:|---:|---:|
| TIME_EXCLUDE_0004_ATR2.0 | **0.998** | +4.66 | +13.25 | +23.83 | 0.987 | 0.999 |
| TIME_EXCLUDE_0004_ATR2.0_DRIFT | 0.967 | +0.77 | +8.68 | +20.07 | 0.865 | 0.994 |
| ATR_STOP_2.0 | 0.991 | +2.39 | +9.94 | +20.72 | 0.961 | 0.990 |
| DIR_4H_DRIFT / TIME_EXCLUDE_0004_DRIFT | 0.967 | +0.70 | +8.64 | +20.28 | 0.865 | 0.973 |
| TIME_EXCLUDE_0004_ATR2.0_BREAKEVEN_1R | 0.979 | +1.51 | +8.29 | +15.06 | 0.924 | 0.974 |
| TIME_EXCLUDE_0004 | 0.882 | −2.30 | +7.04 | +19.04 | 0.672 | 0.871 |
| FILTER_SPREAD_0.60 / SPREAD_EXCLUDE_0.60 | 0.776 | −4.60 | +5.10 | +17.10 | 0.518 | — |
| INCUMBENT | 0.723 | −5.30 | +3.52 | +16.04 | 0.454 | — |

Stress MC = per-draw extra delay U{0,1,2} min and cost U{base, doubled}, fixed fills (`mc_stress_round6.json`). These distributions resample the selection sample only; they say the train configuration is not a small-sample fluke *on the sample it was selected on*, not that it generalises.

## 5. Sharpe / PSR / DSR (base/fixed/lat0; N=11 trials = this round's variants; N=49 adds all earlier rounds)

| Variant | n | Sharpe/trade | PSR | DSR N=11 | DSR N=49 |
|---|---:|---:|---:|---:|---:|
| TIME_EXCLUDE_0004_ATR2.0 | 10 | +1.116 | 0.966 | 0.788 | 0.653 |
| DIR_4H_DRIFT / T0004_DRIFT / T0004_ATR2.0_DRIFT | 8 | +0.916 | 0.944 | 0.693 | 0.529 |
| TIME_EXCLUDE_0004_ATR2.0_BREAKEVEN_1R | 11 | +0.563 | 0.946 | 0.430 | 0.187 |
| ATR_STOP_2.0 | 13 | +0.539 | 0.951 | 0.396 | 0.152 |
| TIME_EXCLUDE_0004 | 10 | +0.504 | 0.915 | 0.370 | 0.157 |
| FILTER_SPREAD_0.60 / SPREAD_EXCLUDE_0.60 | 12 | +0.293 | 0.835 | 0.136 | 0.027 |
| INCUMBENT | 13 | +0.217 | 0.778 | 0.075 | 0.010 |
| STRUCT_STOP_2.0 | 13 | −0.170 | 0.293 | 0.005 | 0.000 |

## 6. Promotion decision (protocol rule, mechanical)

None of the 11 varieties satisfies all five conditions → **no promotion**; `promotion_decision_round6.csv`, `decision_round6.json`. The Round-5 leader remains the leading candidate. Frozen tracking set: `frozen_tracking_set_round6.json` (leader unchanged; round-6 hypotheses recorded as rejected/runner-up).

## 7. Report-only partitions (NOT used for selection)

**Validation Dec 1–4 (base/fixed/lat0).** INCUMBENT n=6 +5.64R; TIME_EXCLUDE_0004 n=4 +4.76R; TIME_EXCLUDE_0004_ATR2.0 n=4 **−1.30R**; ATR_STOP_2.0 n=5 +0.65R; DIR_4H_DRIFT n=3 +5.82R; TIME_EXCLUDE_0004_DRIFT n=3 +5.82R; FILTER_SPREAD_0.60 n=6 +5.64R; STRUCT_STOP_2.0 n=6 +2.75R; SPREAD_EXCLUDE_0.60 n=6 +5.64R; TIME_EXCLUDE_0004_ATR2.0_DRIFT n=3 −0.25R; TIME_EXCLUDE_0004_ATR2.0_BREAKEVEN_1R n=4 −2.30R.

**Explore Dec 7–14 (known, not pristine).** INCUMBENT n=10 −4.60R; TIME_EXCLUDE_0004 n=3 +2.82R; TIME_EXCLUDE_0004_ATR2.0 n=3 +0.53R; ATR_STOP_2.0 n=9 −2.79R; DIR_4H_DRIFT n=1 +1.94R; TIME_EXCLUDE_0004_DRIFT n=1 +1.94R; FILTER_SPREAD_0.60 n=7 −1.42R; STRUCT_STOP_2.0 n=9 −3.48R; SPREAD_EXCLUDE_0.60 n=7 −1.42R; TIME_EXCLUDE_0004_ATR2.0_DRIFT n=1 +1.94R; TIME_EXCLUDE_0004_ATR2.0_BREAKEVEN_1R n=3 +1.90R.

**Prospective Dec 15 partial (map 6773; 00:00–07:38Z).** INCUMBENT n=1 −1.06R; ATR_STOP_2.0 −1.07R; FILTER_SPREAD/SPREAD_EXCLUDE −1.06R; STRUCT_STOP_2.0 −1.07R; all hour-filtered/drift-filtered variants 0 trades (breakeven variant 0 trades). Re-score at session close.

## 8. USD/oz comparability (base/fixed/lat0; R×stop_dist summed)

Leader +75.62; drift combo +55.66; ATR_STOP_2.0 +56.75; DIR_4H/T0004_DRIFT +47.60; breakeven +36.26; TIME_EXCLUDE_0004 +37.00; FILTER/SPREAD +26.40; INCUMBENT +21.10; STRUCT −58.10. Mean stop distance: leader 5.60; drift combo 5.71; ATR 5.69; breakeven 5.38; STRUCT 11.30; fixed-$5 variants 5.00.

## 9. What this round closes — and what remains

- The predeclared refinements are exhausted: struct stop (H1), spread-proxy (H2), triple combo (H3), breakeven (H4) all fail the promotion rule; the two descriptive tails (cap 8.0, 30-min time stop) are negligible/worse. No further train-side selection is recommended — additional searching on 10 sessions would be noise-fitting.
- The evidence gate remains NOT met (0–1 prospective trades, 1 partial session). The next step is the **prospective paper ledger** (see `PAPER_LEDGER_DESIGN_NOTE_2026-12-15.md`): frozen rule, automated daily scoring, append-only ledger, no tuning. Ledger scope agreed with the user: leading candidate + INCUMBENT + TIME_EXCLUDE_0004.

## 10. Files (workspace `work/r6/`)

Code: `r6_engine.py`, `score_round6.py`, `score_round6_extras.py`, `make_figs.py`. Protocol/hash: `protocol_round6.json`, `protocol_round6.sha256`, `protocol_freeze_log.txt`. Verification: `results/round6_port_verification.json`. Results: `results/ranking_exttrain.csv`, `stress_matrix_exttrain.csv`, `session_results_exttrain.csv`, `trades_*_exttrain.csv`, `suppressed_*`, `funnel_*`, `sharpe_layer.csv`, `dsr_layer.csv`, `mc_summary.json/.csv`, `mc_stress_round6.json`, `promotion_decision_round6.csv`, `decision_round6.json`, `usd_comparability_round6.json`, `trade_diffs_vs_leader_round6.json`, `h5a_atr_cap_report.json`, `h5a_atr_cap_trades.csv`, `h5b_time_stop_report.json`, `h5b_time_stop_30m_trades.csv`, `variants_validation_r6.csv`, `variants_explore_dec07_14_r6.csv`, `prospective_dec15_partial_round6.json`, `run_log_score_round6.txt`, `run_log_score_round6_extras.txt`, figures `fig_equity_exttrain.png`, `fig_stress_rank.png`, `fig_mc_P.png`. Frozen set: `frozen_tracking_set_round6.json`.
