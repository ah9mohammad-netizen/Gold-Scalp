# Admin-grid construction and strategy research

## Purpose and separation

`admin_grid_research.py` runs an exploratory paper-only study beside the frozen daily ledger. The original `trades.jsonl` remains the admin-grade-path experiment. The new `grid_trades.jsonl` is a separate construction-method × frozen-strategy experiment. Neither contains admin-confirmed fills, broker trades, or live orders. The frozen `ledger/` and `engine.py` semantics are not changed.

## Grid hypotheses

- `ADMIN_REFERENCE`: selected published admin zones, unchanged.
- `REGULARIZED_ADMIN`: generated from those published zones alone. It keeps the minimum and maximum admin zone centers, uses the admin median zone width, and lays equal-spaced centers across that range with an interval count rounded from the admin median center gap. It requires at least two valid zones and distinct centers; otherwise no synthetic grid is invented.

`grid_benchmarks.jsonl` records map lineage plus geometry-only measures: zone count, width and spacing, mean distance from a generated center to its nearest admin center, and the fraction of zones intersecting any admin zone. Those describe construction similarity, not market fit or profitability. `grid_trades.jsonl` replays each method with `LEADER`, `INCUMBENT`, and `TIME_EXCLUDE_0004` parameter dictionaries from `frozen_spec.json`, using the existing engine and base simulated costs. It is append-only and distinct from `trades.jsonl` and `ledger/`.

The strategy matrix intentionally stays small. Do not tune the map, grid, or strategy based on prospective outcomes and then report those same outcomes as unbiased validation. Any subsequent method changes need versioned hypotheses and a new out-of-sample period. The reference and generated grids share a map, dates, prices, and rule variants; treat comparisons as paired/correlated, not independent samples.

## Required checks before a conclusion

1. Verify parsed map IDs, zones, revision/continuation selection, publication timestamps, and carried-forward map lineage against original posts.
2. Audit quote coverage by session, including both sides, gaps, stale intervals, spread and early closes. A raw 30-bar minimum is not a complete-session definition.
3. Keep partial/open marks apart from finalized paper trades. Check timestamp eligibility and costs, and resolve any same-bar stop/target ambiguity using the declared engine rule.
4. Compare reference and generated methods on shared map-date/strategy pairs; report trade count, total and mean R, drawdown, session-level results, cost stress, and missing/eligible sessions. Do not pool across methods or the 15 original grade paths.
5. Require sufficient prospective, complete-session evidence and review all failures before drawing a strategy conclusion. The existing 100-trade/20-session counters are reminders, not profitability tests or permission to trade.

The published channel archive is now documented in `docs/ADMIN_GRID_ARCHIVE_REVIEW.md`, with per-date parsed map lineage in `docs/admin_grid_channel_audit.json`. The current regularization remains an admin-anchored geometry control, not an independent grid predictor. The three frozen engine rules also do not fully encode the admin's published direct-entry/pullback playbook. The code creates an evaluable comparison but does not establish that a generated grid or strategy works. Live deployment and broker execution are out of scope.
