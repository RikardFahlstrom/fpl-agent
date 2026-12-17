# fpl-agent

An FPL decision engine, run by hand; `README.md` covers install and use. A run produces
**Instructions** for the target gameweek (`CONTEXT.md`): moves, chip, captain, vice-captain,
XI and bench order. `src/fpl_agent/engine/` is the real work and `api/` the FPL side of the
wire it reads through. `learnings/` and `logs/` are the committed reasoning trail: what
`settle --learn` and `make record` leave there is committed, not scratch.

## Commands

**Run the full workflow from the repository root with `make now`.**

`now` is the default Make target, so bare `make` also starts a live run. The job captures
current data, refreshes inputs that are due, settles eligible gameweeks, and generates the
brief. The brief flags a locked gameweek and explains when Instructions are unavailable.
See `docs/SCHEDULING.md` for step order and skip conditions.

`make status` is read-only and ends with a `next:` line. Check its warnings even when the
run exits successfully. The `##` comments in `Makefile` list the other targets.
Use `/fpl-deadline` before a deadline and `/fpl-settle` after a gameweek. Transfers are
made by hand.

## Verify the effect, not the invocation

Check the output or warehouse state for the result you expect. Past bugs reported success
without capturing the squad, graded unfinished gameweeks, or treated 0% rival ownership
as unknown. For code changes, run `make test` and `make lint`. Verify behavior against live
FPL data when the change depends on it.

## Invariants

- **Read [FPL rules](docs/FPL_RULES.md) before advising on chips, transfers or
  deadlines, or changing their logic.** Verify the current season, entry state
  and published deadlines against FPL. Treat dated examples as historical.
- **Read scoring weights from `game_config`.** FPL can change them between seasons.
  See `engine/scoring.py`.
- **Bump `MODEL_VERSION` (`engine/projection.py`) on any change that moves projections.**
  Both versions then sit in the warehouse and can be compared.
- **Grade a gameweek only once it has finished.** Absence of an actual is a zero only
  after the fixtures are played. See `engine/warehouse.Gameweek.finished`.
- **A settled gameweek keeps its projection.** The graded row is the record of what the
  model believed before the result; to re-score it, bump `MODEL_VERSION`. See
  `engine/projection.SettledProjection`.
- **Snapshot before deciding.** `bootstrap-static` is current-state only, overwritten in
  place with no history; a gameweek without a snapshot can never be learned from.
- **Absence of a row is data.** No `player_gameweek` row after a finished gameweek is a
  zero; a player in no rival squad is owned by 0%.
- **`make record` only when the user says what they did.** Recording is a claim about what
  they did, not a step in a plan: moves by number (`--all` only if they made all of it),
  and the captain and chip actually played, stored beside the recommended ones.
- **Credentials stay in `fpl-agent.ini`** (gitignored). Point at the file or the browser
  login flow; the values never enter the conversation.

## Further reading

- `CONTEXT.md` — before using Instructions, stance, job, due, Plan, Step, capture in code or prose.
- `docs/FACTS.md` — before working in `engine/`; per-subsystem facts and where they live.
- `docs/SCHEDULING.md` — before touching the run, its lock, or the exit codes.
- `docs/PLAN.md` — the roadmap; before picking up new work.
- `docs/agents/issue-tracker.md`, `triage-labels.md`, `domain.md` — before filing,
  labelling or triaging on GitHub, or looking for ADRs.

## Plan Mode

- Keep plans short and scannable.
- End each plan with the unresolved questions that need my answer, if any.
