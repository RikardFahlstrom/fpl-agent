# fpl-agent

A Fantasy Premier League decision engine. Run by hand before a deadline, it captures the
market, projects expected points for every player, and produces one set of **Instructions**
for the gameweek — the transfers to make (possibly several, possibly none), the chip to play
or to hold, the captain and vice-captain, the starting eleven and the order of the bench —
chosen for where you stand in your own league. After the gameweek it grades its projections
and its Instructions against what happened.

Run **`make now`** after setup. Read the terminal summary or open `logs/gwNN.md`
for the supporting numbers. Transfers and chip activation stay manual. The engine
runs locally without an AI service.

## Install

Prerequisites: **Python 3.10 or newer**, `git`, `make`, and [uv](https://docs.astral.sh/uv/),
which owns the virtualenv and the lockfile:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh    # installs uv to ~/.local/bin
```

```bash
git clone git@github.com:RikardFahlstrom/fpl-agent.git
cd fpl-agent
uv sync --locked
uv run --locked prek install               # contributors, once per clone
uv run --locked playwright install chromium         # only for the first credential login
```

## Configure

```bash
cp fpl-agent.ini.example fpl-agent.ini
chmod 600 fpl-agent.ini              # it holds a password in plaintext
```

```ini
[auth]
auto_login = true
email = you@example.com
password = ...

[rivals]
leagues = 920863          ; measure ownership against these leagues only; the first one
                          ; is the league your stance (Protect or Chase) is set from
                          ; required: rivals and recommend stop while it is empty
```

Every setting is also an environment variable (`FPL_AUTO_LOGIN`, `FPL_EMAIL`, …) and
**the environment wins**. `*.ini` is gitignored. After the first login a token is cached in
`~/.config/fpl-agent/session.json`, and credentials are no longer needed.

The first `make now` handles browser login. Later runs use the cached session.
Keep the token cache on one machine because the account service rotates refresh tokens.

## Run

```bash
make now             # the one to reach for: capture, settle, update every number, advise
make now DRY=--dry-run   # see what it would do first
make status          # read-only: does the warehouse agree with itself, and what is next?
make record ARGS='--move 1 --captain Haaland --chip none'   # what you actually did
make settle GW=3     # settle one gameweek by hand: grade, draft a learning
make brief           # rewrite logs/gwNN.md without capturing again
make test
```

Each run refreshes your squad, the market, fixtures, lineups and player results.
It reads the updated database, grades newly finished rounds, updates forecasts,
fetches standings and the latest public rival squads, and writes the brief.
If the deadline has passed, the engine waits for FPL to publish a new target before advising.
The run lock protects the rotating login token.

**Automatic learning** compares actual points with unadjusted forecasts by position.
Starting with model 0.6.0 history, the engine tests each correction on later rounds.
It requires three prior rounds and 100 player observations, shrinks the correction
toward zero with 1,000 prior points and caps it at ±5%. A position only qualifies
when the correction has reduced cumulative squared error on subsequent rounds.
The brief reports qualifying positions and reviews the latest graded advice.
Larger model changes remain proposals in `learnings/`.

**Development** uses the locked uv environment. The prek hook runs Ruff on staged
Python files and the full test suite. Run `uv run --locked prek run --all-files`
to check the whole repository.

**The Instructions** open the terminal output and the brief, in a fixed order every run:

- **Stance** — Protect when you are first in your league (stay close to what the field
  holds), otherwise Chase (prefer players few rivals hold, pulling harder the further
  behind). One small weight, `stance.RANK_WEIGHT`, adjusts the moves, the captain and the
  chip; it is uncalibrated, and at zero the advice is plain expected points. The line says
  the mode, the gap and the score adjustment. Stale or missing ownership is never used — the line
  says so instead.
- **Chip** — compare opening choices on the same four-gameweek horizon, or through
  the final fixture when closer. Each choice gets its own continuation. One chip may
  be used per week. There is no minimum gain required to play an expiring chip.
  For chips available beyond the horizon, the best projected later gain on today's
  squad estimates the value of saving each chip. This approximation ignores conflicts
  between later chip dates.
- **Moves** — the optimizer considers every legal transfer count each week, including
  rolling. Each paid move costs the full hit. Free Hit restores the permanent squad
  and bank after one week. Wildcard changes persist. Both preserve free transfers.
  The plan uses today's prices and availability, the captured selling prices, squad
  quotas, club limit and transfer cap. It recalculates on each run.
- **Starting XI, Captain, Vice-captain, Bench** — the best legal eleven on the squad after
  the moves, the captain with the why, a vice-captain, and the bench in the order the
  automatic substitutions will use it, each with a short reason.

Each run appends one record of its Instructions to the warehouse, tagged with the model
version and the capture it came from. `make settle` later grades the last one before the
deadline in the points actually scored: the captain against the other starters, the XI and
the bench order against the best possible, and the plan against doing nothing.

**Recording is a claim, not a step.** `make record` records exactly what it is told:
`--move N` for each move of the plan you made (or `--all`, if you made all of it), `--captain
NAME`, `--chip CHIP|none`. Captain and chip are stored beside the recommended ones so
deviations can be graded. A bare `make record` records nothing.

**Reading the brief.** `logs/gwNN.md` opens with the Instructions block and then the same
lines every run — Ownership, Chips, Availability, Deadline, Learnings, Data — each saying
"none" or "not evaluated" when there is nothing, so you look at the same line every time.
The Chips table shows projected points after hits and the score used for ranking.
The score also includes the league adjustment and any estimated future chip value
forgone. An opening choice's margin compares the entire plan, including later moves.
Only the next week has published lineup predictions.

The mixed-integer solver chooses each week's squad, formation and captain together.
The objective counts the starters, captain bonuses and any boosted bench, less hits.
Bench order and vice-captain use projected scores. Substitutions are scored in
historical replays, with no speculative autosub points added to the objective.
An unproven solve yields no transfer or chip recommendation.

Run **`make backtest`** to replay the latest usable snapshot before each finished
deadline in memory. See [the replay report](docs/BACKTEST.md) for results, sample
limitations and the distinction between individual decisions and a season simulation.
`make recommend` also prints a diagnostic ranking of individual swaps.

The individual steps are `fpl-agent snapshot`, `project`, `rivals`, `recommend`, `settle`,
`record`, `status` and `brief` — run `fpl-agent` for the list. The order matters: actuals
feed the projection's rates, and rivals must exist before ownership means anything. It is
stated once, in `engine/schedule`. `settle` reads `finished` from the warehouse rather than
the API, so a gameweek cannot be graded until a snapshot has refreshed its fixtures — which
is one of the things `make now` gets right for you.

Snapshot before every decision. `bootstrap-static` serves current state only — prices,
ownership and price forecasts are overwritten in place with no history endpoint — so a day
not captured can never be recovered. Snapshotting **refuses to run** if it cannot capture
your squad, because selling prices, bank and free transfers exist in no public endpoint. Pass
`--allow-partial` to take the market alone. See [docs/SCHEDULING.md](docs/SCHEDULING.md) for
what a run does, its lock, and the exit codes.

## Use from Claude Code

Optional. A session started in this checkout loads the skills in `.claude/skills/`: the
`/fpl-*` ones — `/fpl-deadline`, `/fpl-settle`, `/fpl-learn`, `/fpl-verify` — wrap the
`make` targets with what to check and when not to act (`/fpl-learn` walks the proposed
learnings with you, in plain words, and applies or rejects each only on your say-so); `ls
.claude/skills/` is the current list. The skills read the same warehouse and logs the
commands write, so what Claude sees is what `make status` sees, not a second opinion.

## How it works

| Stage | What it does |
| --- | --- |
| `snapshot` | Market, fixtures, scoring rules, your squad and predicted lineups into SQLite |
| `projection` | Expected points per player over a four-gameweek horizon, weights read from FPL's own `game_config` |
| `rivals` | Rival squads and the league table from your leagues, for ownership and for your stance |
| `strategy` | Weekly squads, chip choices, captains, hits and transfer rollover |
| `instructions` | The XI, captain, vice-captain, bench, the transfer plan and the chip, as one value, stored per run |
| `settle` | Grades projections against actuals, slices the error, drafts a learning, grades the Instructions |
| `record` | Logs the moves, captain and chip you actually played |

Projections carry a `model_version`, so a weight change is measured against the previous
version on the same gameweeks rather than silently replacing it.

## Layout

```
src/fpl_agent/
  api/               the FPL side of the wire: client, auth, headless_auth,
                     account; and rotowire_scraper, the one other source
  engine/            snapshot, actuals, lineups, calibration, projection, scoring, pricing,
                     rivals, recommend, moves, stance, instructions, grading,
                     recording, settle, status, brief, schedule, storage
  config, cli        settings from fpl-agent.ini; the `fpl-agent` command
.claude/skills/      /fpl-deadline, /fpl-settle, /fpl-learn, /fpl-verify,
                     /claude-md-review
tools/               one-off developer scripts; nothing depends on them
docs/                PLAN.md, SCHEDULING.md, FACTS.md, adr/
learnings/           what the model learned, as markdown with frontmatter
logs/                the gameweek briefs, and actions.jsonl: decisions taken, append-only
```

`logs/actions.jsonl` is created by the first `fpl-agent record` run and `learnings/` by the
first `fpl-agent settle --learn`; both are tracked once they exist.

`data/fpl.db` and `fpl-agent.ini` are gitignored. Conventions and invariants are in
[AGENTS.md](AGENTS.md) and the roadmap in [docs/PLAN.md](docs/PLAN.md).

## Licence

MIT — see [LICENSE](LICENSE). The FPL API client and browser login in `api/` derive
from [lewis-king/fpl-mcp-server](https://github.com/lewis-king/fpl-mcp-server), also
MIT; its notice is in [LICENSE-THIRD-PARTY](LICENSE-THIRD-PARTY).
