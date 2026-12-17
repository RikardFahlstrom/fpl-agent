# Facts worth not rediscovering

Per-subsystem knowledge that cost something to learn. Each one also lives in the docstring
of the code it constrains — that copy is the authority, and this table is an index so you
can find out a fact exists before you need it.

Read this when you are working inside `engine/`. It is not loaded into every session; the
standing rules are in [CLAUDE.md](../CLAUDE.md).

| Fact | Where |
| --- | --- |
| Price change rule: Predicted Progress > 100% is "Very Likely"; `likelihood` is a derived band of the same number | `engine/pricing.py` |
| Defensive-contribution thresholds (DEF >= 10, MID >= 12) are not published; derived from the 622 played appearances, not the 1236 stored rows | `engine/scoring.py` |
| `/me/` carries no league membership - leagues are on `entry/{id}/` | `api/account.leagues` |
| `league_type` `x` is a private league, `s` is global and unusable ("Overall" has ~9.9M entries) | `engine/rivals.py` |
| League standings (`leagues-classic/{id}/standings/`) are public and always current; a session is needed only to learn membership from `/me/`, and picks are hidden until the gameweek starts | `engine/rivals.refresh_standings`, `rivals --standings-only` |
| Per-90 rates from tiny samples must be shrunk toward a prior | `engine/projection.shrink` |
| The sell-on fee returns only half of any profit, so budget grows slower than the market | `engine/pricing.py:9` |
| The account service rotates the refresh token on every exchange, so two concurrent refreshes leave one caller holding a dead credential | `api/headless_auth.save_refreshed_session` |
| Rival picks for a round exist only after its deadline, so ownership is fresh when the rivals gameweek is not behind the last *finished* one; stale ownership is not shown anywhere rather than shown with a caveat, and every channel renders a move through one function | `engine/warehouse.OwnershipSource`, `recommend.move_lines` |
| Only the next round has predicted lineups. Recent starts, minutes, opponent strength and venue inform projections | `engine/forecast_inputs`, `engine/projection` |
| The club limit is FPL's `game_config` rule `squad_team_limit`, read once into the held squad; the chip rebuilds used a hardcoded 3 while transfers read the published one | `engine/held.team_limit` |
| The planner scores the bench only during Bench Boost. Standalone single-swap diagnostics discount bench points | `engine/strategy`, `engine/held` |
| Each `recommend` row is priced as the *next* transfer you would make, not as the nth move of a plan; a plan's hits accumulate in `strategy.solve_calendar` | `engine/recommend.transfer_price`, `recommend.py:131` |
| `recommend` ranks single swaps. Multi-transfer plans are `strategy.solve_calendar` (how many, netting hits beyond the free transfers, all legal counts, proven optimal or not advice) and `hedge`'s (matching the field): it solves for the best squad within 1-3 changes of yours with a template player forced in, charges the hit once for the set (`max(0, changes - free)`), and treats the field as keeping every fit player; the distance it reports is the L1 gap between your multipliers and the field's average ones | `engine/hedge`, `squad.best_squad(base, max_changes, required)` |
| The deadline is FPL's own `deadline_time`, stored per capture for every published gameweek; without one (older captures or missing events) it is derived as 90 minutes before the first kickoff, played or not - which a postponed opening fixture would move while the real deadline stays | `engine/warehouse.deadline`, `storage.create_snapshot` |
| The scheduler reported the *last* failing step's code, so a lost snapshot (3) arrived wearing whatever a later recoverable step exited | `engine/schedule.Outcome` |
| The old shell entry point's `FPL_DB` reached the queries it asked and not the commands it ran, so a non-default warehouse was planned from one database and written to another | `engine/schedule.SubprocessExecutor` |
| "Ready to settle" (finished, projected from a capture targeting the round, ungraded under the version) and "actuals fetched" (at least eleven a side per played fixture; zero never passes) are one ledger, read as a value by `settle`, `status` and the scheduler; a fourth copy in the old shell entry point offered a round still being played and stepped over an ungraded one | `engine/warehouse.GameweekLedger` |
| Instructions are chosen under a stance - Protect when first in the first configured league, else Chase with a pull scaled by the gap - via one small uncalibrated weight on the rivals' effective ownership; at zero weight the advice is plain expected points, and stale or missing ownership is never used | `engine/stance` |
| Each opening chip choice has an optimized continuation over the same horizon. Later chip opportunities beyond it are estimated independently | `engine/strategy.compare`, `engine/strategy.future_values` |
| Each run appends one Instructions record per capture, never updated and never for a finished gameweek; `settle` grades the last one made before the deadline in actual points, and says so when there is none | `engine/instructions.store`, `engine/grading` |
| Once the target gameweek's deadline has passed it is locked: nothing is evaluated for it until a capture targets the next one | `engine/warehouse.locked_note`, `engine/schedule.due` |
| A double gameweek has two fixture rows per player. Settlement and captain grading sum them before applying multipliers | `engine/storage.py`, `engine/settle.py`, `engine/grading.py` |
