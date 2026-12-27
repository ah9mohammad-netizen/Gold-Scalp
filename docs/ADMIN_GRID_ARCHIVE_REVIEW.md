# Review of the published Telegram grid archive

## What was in the export

The source is `admin_grid/maps/channel_posts.jsonl` plus the cached Telegram HTML pages from the supplied volume export. It contains 2,479 channel posts dated 2026-10-29 through 2026-12-26. The raw post cache can hold a quoted reply preview before the author's actual text; the frozen parser selected that preview on some posts, and it also missed old comma-separated bands and reposts with several zones on one physical line. This was material: a quoted fragment was being misread as a revised complete map. The research-only `admin_map.py` adapter now restores actual message bodies from cached HTML (excluding `js-message_reply_text`), normalizes the older comma format, sorts reversed band endpoints, expands packed bands, and retains original post/source-line lineage. The raw JSONL remains intact; the monitor now writes a resolved `channel_posts_actual.jsonl` snapshot for research. The frozen `parse_map.py` and frozen ledger path are unchanged.

Reproducible inventory, generated from the user's archive with `python tools/audit_admin_grid_posts.py <channel_posts.jsonl> --html-dir <html-cache> --output <file>`:

- 2,275 of 2,479 messages had actual message bodies recovered from cached HTML; **all 44 parsed map-post records were HTML-restored**.
- 44 actual map-post records across 37 stated trading dates, 2026-10-30 through 2026-12-24. Records include reposts and continuations; they are not 44 independent daily maps.
- The existing same-date selection/deduplication rule leaves selected zones on all 37 dates; no map zones were invented to fill gaps.
- Selected per-date zone count: 20–81, median 35. Median band width across selected dates: $1. Median gap between adjacent zone centers, taking the median within each date and then across dates: $7.25. These are descriptive summaries, not a rule for generating future levels.
- Selected zone grades total 258 `max`, 240 `normal`, 185 `mixed_normal_max`, and 662 unmarked/static bands. Red/blue marker interpretation is preserved from the parser and remains subject to post-level audit.
- The archive selection reports four duplicate posts removed and one full-revision replacement. Dec 4 correctly combines post 5986 with post 6020's lower continuation. The quoted fragment in post 5507 is not treated as a complete replacement for post 5506 after HTML restoration.

The full per-date and lineage results are in `docs/admin_grid_channel_audit.json`. The downloaded source export remains outside Git.

## Rules stated by the admin (not a complete mechanical specification)

- Published map post 5631 (Nov 23, map for Nov 24), repeated in later map posts including 6128 (Dec 6, map for Dec 7), states: take the map lines according to the rules; target 70–140 pips, stop 70 pips, and take the pullback; do not trade without a stop. Pip-to-price conversion must be verified for the quoted XAU/USD feed before replay.
- Post 6111 (Dec 6) describes, per line, one direct sell, one direct buy, one pullback sell, and one pullback buy; it says a second same-direction opportunity may be taken after an earlier one loses. This is descriptive guidance, not enough to uniquely specify trigger/confirmation timing.
- Post 7128 (Dec 25) describes levels as market reaction areas, a Plan B after a stop, daily risk limits, avoiding emotional revenge trading, and stopping after three consecutive losses on a bad market day. It also describes breakout-close followed by a pullback in the new direction.

These posts provide actual ground-truth grids and meaningful strategy constraints. They do not disclose the admin's grid-generation algorithm; a model that recreates it must be evaluated against these posted zones without using the target day's future prices. A faithfully executable strategy still needs an explicit, frozen definition of the close/break, pullback depth, re-entry, target selection, pip value, session boundary, and simultaneous-hit handling. Do not silently substitute the unrelated frozen `LEADER`/`INCUMBENT` rules for the admin's described method.

## Correction to the previous code change

`REGULARIZED_ADMIN` in `grid_research.py` starts from the already-published admin grid and equalizes its zone-center spacing. That can be retained as a geometry/control arm, but it is **not an independent grid-making system**, does not infer levels from prior market data, and cannot satisfy the user's primary grid-generation goal on its own. `grid_trades.jsonl` likewise uses three frozen strategy sets, not a faithful implementation of the admin-described pullback/direct-entry playbook. These distinctions are now explicit in the code/docs.

Next research work must use the archived posts as map labels, produce candidate levels from only information available before each target map/session, and evaluate those candidates against the selected published map (with date-aware publication cutoffs). Then separately replay the admin-described trading rules on both the published and generated grids using bid/ask quotes, realistic pip conversion, and shared-opportunity comparisons. The export's Dec 20–24 quote coverage is short and gapped, so it is not enough to conclude profitability.
