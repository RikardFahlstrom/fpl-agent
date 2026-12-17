# FPL rules for chips, transfers and deadlines

Season 2026/27 · Checked 17 December 2026 · Times shown in Europe/Stockholm.

Use the [official rules](https://fantasy.premierleague.com/help/rules) and
[FPL FAQs](https://fantasy.premierleague.com/help/faqs) for game mechanics.
Before giving advice, check the latest FPL event deadline, game settings and
authenticated squad. Refresh this page when the season or rules change. The
dated example below is historical once the next deadline passes.

## Deadlines

- Save transfers, starting XI, captain, vice-captain, bench order and chip choice
  **before** the gameweek deadline. At the deadline the team locks. Later
  changes apply to the following gameweek, even for players yet to kick off.
- FPL normally locks 90 minutes before the first kickoff. Fixtures can move.
  FPL says deadlines will not change within 24 hours of their scheduled time.
- Use the published event `deadline_time` in preference to calculating from
  fixtures. A postponed opener can make a calculated deadline too late.
  Store UTC and convert using `Europe/Stockholm` for daylight saving.
- If the deadline has passed, wait for a capture targeting the next open
  gameweek before issuing new advice. If the deadline is unknown, flag it.

Source — [FPL team changes and deadlines](https://fantasy.premierleague.com/help/faqs).

## Chip availability and activation

Each half has one Bench Boost, Triple Captain, Wildcard and Free Hit. Play
**at most one chip per gameweek**. Unused first-half chips expire when GW19
locks. GW19 itself is playable. The second set opens for GW20 and expires at
the GW38 deadline. No unused chip carries over.

| Chip | First set | Second set | Effect | How to activate |
| --- | --- | --- | --- | --- |
| Bench Boost | GW1–19 | GW20–38 | All 15 players score, including the four substitutes. Normal captain bonus applies. | Save on Pick Team. Can cancel before lock. |
| Triple Captain | GW1–19 | GW20–38 | Captain scores three times their points in total. | Save on Pick Team. Can cancel before lock. |
| Wildcard | GW2–19 | GW20–38 | Unlimited free transfers. The new squad stays. | Confirm transfers with the chip selected. Irreversible once confirmed. |
| Free Hit | GW2–19 | GW20–38 | Unlimited free transfers for one gameweek. The previous squad returns. | Confirm transfers with the chip selected. Irreversible once confirmed. |

- A new entry has unlimited transfers before its first deadline. Its Wildcard
  and Free Hit become available after that first gameweek. Check the entry's
  reported status even when a season window is open.
- A pending transfer chip still requires confirmation. Verify its active status
  in FPL. Confirmed ordinary transfers cannot simply be undone.
- Wildcard and Free Hit cover transfers already made for that gameweek, removing
  their hits. With Free Hit, even transfers made earlier in the same gameweek
  are temporary. Restore the squad and cash from the previous deadline, with
  intervening market price changes reflected in player values.
- **No consecutive Free Hits**, including across the reset. Playing Free Hit in
  GW19 makes GW21 the earliest possible second Free Hit.
- If the captain plays no minutes across the gameweek, the vice-captain inherits
  the multiplier. If neither plays, the bonus is lost and the chip is spent.
  In a double gameweek the multiplier applies to the player's combined score.
  Playing in one fixture prevents vice-captain fallback for the other.

Sources — [FPL chip FAQs](https://fantasy.premierleague.com/help/faqs) and
[Premier League chip guide](https://www.premierleague.com/en/news/4362085/when-to-use-your-remaining-chips-in-fpl-before-the-gw19-cut-off).
The current FAQ supersedes the January 2 date in the
[season launch article](https://www.premierleague.com/en/news/4679879/whats-happening-with-fpl-chips-in-202627).

## Free transfers and hits

- After the first deadline, earn one free transfer per ordinary gameweek.
  Bank up to five in total. Rolling at five leaves five. There is no special
  December transfer top-up in 2026/27.
- Each paid transfer costs four points. The normal limit is 20 transfers per
  gameweek, including moves already made. Wildcard and Free Hit lift this cap.
  Bench Boost and Triple Captain use ordinary transfer rules.
- With Wildcard or Free Hit, the next gameweek starts with the same free
  transfer allowance as at the start of the chip week. Two become two.
  Do not add a sixth transfer or reset the balance to one.
- Distinguish the starting allowance from the remaining count shown after
  confirmed moves. Check transfer history when activating a transfer chip
  after making moves. Avoid charging a previous hit twice.

For an ordinary week, let `F` be the opening allowance and `N` all transfers
made for that gameweek. Use the actual hit price and cap from FPL.

```text
hit points = 4 × max(0, N − F)
next allowance = min(5, max(0, F − N) + 1)
```

| Opening allowance | Action | Hit | Next allowance |
| ---: | --- | ---: | ---: |
| 2 | Roll or play Triple Captain without moves | 0 | 3 |
| 2 | Make one transfer | 0 | 2 |
| 2 | Make four transfers | 8 | 1 |
| 2 | Rebuild with Wildcard or Free Hit | 0 | 2 |
| 5 | Make one transfer | 0 | 5 |

Sources — [transfer guide](https://www.premierleague.com/en/news/2174907/fpl-basics-explained-how-to-make-transfers),
[banked transfer FAQs](https://fantasy.premierleague.com/help/faqs) and
[2026/27 changes](https://www.premierleague.com/en/news/4679873).

## Squad and budget constraints

- Start with £100.0m. Keep 15 distinct players comprising two goalkeepers,
  five defenders, five midfielders and three forwards. Buy at most three
  players from one club. If a real-world move puts a fourth player from that
  club in your squad, correct the excess on your next transfer.
- Field one goalkeeper, three to five defenders, two to five midfielders and
  one to three forwards. Choose distinct captain and vice-captain from the XI.
  The reserve goalkeeper replaces only the goalkeeper. Outfield substitutes
  enter in priority order subject to a legal formation and having played.
- Budget a set of moves together. Available funds equal cash plus the selling
  prices of players leaving. Incoming players cost their current market price.
  A retained player keeps their original purchase history.
- Use FPL's selling price. On a rise, the manager keeps half the profit rounded
  down to £0.1m. A purchase at £7.5m now worth £7.8m sells for £7.6m. A price
  fall below purchase cost is borne in full. Buying back costs market price.

Sources — [FPL squad rules](https://fantasy.premierleague.com/help/rules)
and [selling price FAQs](https://fantasy.premierleague.com/help/faqs).

## Dated example from capture 60

On 17 December 2026 the entry had two free transfers, £0.1m cash, Wildcard
played in GW3 and Bench Boost played in GW8. Triple Captain and Free Hit were
available. To use both, play one **by the GW18 deadline** and the other by
the GW19 deadline at the latest.

| Gameweek | Stockholm deadline | Evidence |
| --- | --- | --- |
| GW16 | Sat 19 Dec 2026, 12:00 | Captured FPL event deadline |
| GW17 | Sat 26 Dec 2026, 12:00 | Captured FPL event deadline |
| GW18 | Tue 29 Dec 2026, 19:00 | Captured FPL event deadline |
| GW19 | Fri 1 Jan 2027, 19:30 | Captured FPL event deadline and FPL FAQ |

## Repository guidance

- Run `make now` for fresh advice and inspect `make status`. Read the entry's
  chip status, window, bank, selling prices and remaining transfers in
  [held.py](../src/fpl_agent/engine/held.py). Read global limits and chip
  windows from `game_config`. Use [warehouse.py](../src/fpl_agent/engine/warehouse.py)
  for deadline precedence and [the current brief](../logs/gw16.md) only for GW16.
- [The planner](../src/fpl_agent/engine/strategy.py) compares legal transfer
  counts, rolling, full hits and chip schedules over up to four weeks. It
  assumes today's prices and availability. It estimates later chip value
  separately. These are modeling choices. There is no FPL minimum gain for
  playing a chip. Use expiring chips when they improve the plan.
- Check the GW19–20 transition explicitly. The planner uses the captured
  entry's available chips and cannot assume next period's chips are already
  available. The capture records previous picks, bank and active chip, plus
  the current opening transfer allowance. After earlier transfers, the planner
  matches the previous squad to saved purchase prices. If that fails, it flags
  and excludes a new Free Hit or withholds an unverifiable active plan.
- Advice is manual. Never execute moves or activate chips. Record only actions
  the user confirms.
