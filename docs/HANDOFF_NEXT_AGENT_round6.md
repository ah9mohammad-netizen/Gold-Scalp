# HANDOFF — after Round 6 (2026-12-15 ~08:25Z)

## State

- **Leading candidate (unchanged): TIME_EXCLUDE_0004_ATR2.0** — skip entry hours 00–03 UTC; stop = 2.0 × ATR14 (1m mids at signal bar); target = 2 × stop distance; R = net USD/oz ÷ stop distance. Extended-train: min +11.19R over the 12-cell stress grid (base +13.33R, n=10/7 sessions, 80% wins, maxDD −1.07R, excl-best +7.60R, CI [+0.45,+1.93], MC P 0.998, stress-MC 0.999, DSR 0.788 N=11 / 0.653 N=49).
- Round 6 (protocol `634d391f…`, 08:16:50Z) scored four new low-DOF refinements train-only: none promoted (details: `ROUND6_REPORT_2026-12-15.md`). **Research on the train partition is closed** — additional variants would be noise-fitting.
- Frozen tracking set: `frozen_tracking_set_round6.json` (leader unchanged; 4 promoted round-5 variants; round-6 hypotheses recorded as rejected).
- Evidence gate NOT met: 0–1 prospective trades on 1 partial session (gate: ≥100 trades / ≥20 sessions, positive after doubled costs + worst fills, majority sessions positive, CI excluding zero).
- Paper ledger NOT started. User agreed scope when it starts: leader + INCUMBENT + TIME_EXCLUDE_0004. Design: `PAPER_LEDGER_DESIGN_NOTE_2026-12-15.md`.

## Next agent — do this next

1. **Re-score the closed Dec 15 session** (map 6773, full day) and every new map (6774+): one pass, no tuning, for the tracking set. Dec 15 partial (to 07:38Z) numbers are in `work/r6/results/prospective_dec15_partial_round6.json` — do NOT treat them as the closed day.
2. **Build the daily paper ledger when the user says go** (design note): `run_daily.py` → fetch closed-day Dukascopy 1m bid/ask → load that day's map zones → run the 3 arms with the frozen engine (`work/r6/r6_engine.py` is the reference) → append JSONL ledger (one line per candidate incl. suppressed reasons) + daily summary; cheap $0 scheduler (GitHub Actions cron or local cron); backfill Dec 7–15 tagged `backfill=true` (not prospective evidence).
3. Settle the ATR sizing convention (fixed USD risk vs fixed fractional) before any execution review; get Eplanet/MT5 demo specs.
4. Never tune on validation/explore; never re-open the train partition for new variants.

## Round-6 numbers to carry (train, base/fixed/lat0 unless noted)

| Variant | min R (12 cells) | total R | n | excl-best | MC P(>0) |
|---|---:|---:|---:|---:|---:|
| TIME_EXCLUDE_0004_ATR2.0 (leader) | +11.19 | +13.33 | 10 | +7.60 | 0.998 |
| TIME_EXCLUDE_0004_ATR2.0_DRIFT | +8.85 | +9.49 | 8 | +3.75 | 0.967 |
| ATR_STOP_2.0 | +6.76 | +10.18 | 13 | +4.44 | 0.991 |
| DIR_4H_DRIFT = TIME_EXCLUDE_0004_DRIFT | +4.85 | +9.52 | 8 | +3.70 | 0.967 |
| TIME_EXCLUDE_0004_ATR2.0_BREAKEVEN_1R | +3.91 | +8.24 | 11 | +5.60 | 0.979 |
| TIME_EXCLUDE_0004 | +2.24 | +7.40 | 10 | +1.58 | 0.882 |
| FILTER_SPREAD_0.60 = SPREAD_EXCLUDE_0.60 | +0.18 | +5.28 | 12 | −0.54 | 0.776 |
| INCUMBENT | −1.85 | +4.22 | 13 | −1.60 | 0.723 |
| STRUCT_STOP_2.0 | −6.25 | −2.84 | 13 | −5.60 | — (ineligible) |

Validation: leader −1.30R/4, combo −0.25R/3, breakeven −2.30R/4, STRUCT +2.75R/6, INCUMBENT +5.64R/6. Explore: leader +0.53R/3, combo +1.94R/1, breakeven +1.90R/3, STRUCT −3.48R/9, INCUMBENT −4.60R/10.

## Safety / standing boundaries

Dukascopy 1m OTC proxy only. No credentials, accounts, orders or live trades. No paper bot until the user approves the build and the evidence gate is approached. Never select on test partitions. Negative expectancy is research progress, never profit. Preserve prior rounds' files untouched.
