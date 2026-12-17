"""Plan squads and scoring lineups jointly at the prices known at the deadline."""

import json
from dataclasses import dataclass

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import coo_matrix

from . import held, moves, squad

HORIZON = 4


class Model:
    """Sparse linear constraints with columns addressed by integer index."""

    def __init__(self):
        self.cost, self.upper, self.integer = [], [], []
        self.rows, self.columns, self.values = [], [], []
        self.low, self.high = [], []

    def variable(self, value=0, maximum=1, binary=False):
        self.cost.append(-value)
        self.upper.append(maximum)
        self.integer.append(binary)
        return len(self.cost) - 1

    def constrain(self, terms, low=-np.inf, high=np.inf):
        for column, coefficient in terms:
            self.rows.append(len(self.low))
            self.columns.append(column)
            self.values.append(coefficient)
        self.low.append(low)
        self.high.append(high)

    def solve(self):
        matrix = coo_matrix(
            (self.values, (self.rows, self.columns)),
            shape=(len(self.low), len(self.cost)),
        )
        result = milp(
            self.cost,
            integrality=self.integer,
            bounds=Bounds(0, self.upper),
            constraints=LinearConstraint(matrix, self.low, self.high),
            options={"mip_rel_gap": 0.0},
        )
        if result.status == 2:
            return None
        if not result.success:
            raise moves.NotProven(result.message)
        return result.x


@dataclass
class Market:
    holding: held.HeldSquad
    players: dict
    points: dict
    scores: dict
    buyable: set
    bank_limit: int
    transfer_limit: int

    @property
    def weeks(self):
        return sorted(self.points)


def read_market(conn, holding, start, version, stance, horizon=HORIZON):
    last = conn.execute("SELECT MAX(event) FROM fixture").fetchone()[0]
    if last and last >= start:
        horizon = min(horizon, last - start + 1)
    owned = {p.element_id for p in holding.players} | set(holding.restored_sales or {})
    players, buyable = {}, set()
    for pid, name, team, pos, cost, status, selectable in conn.execute(
        """SELECT element_id, web_name, team_id, element_type, now_cost, status,
                  json_extract(raw, '$.can_select')
           FROM player_snapshot JOIN player USING(element_id) WHERE snapshot_id=?""",
        (holding.snapshot_id,),
    ):
        if status in held.BUYABLE and selectable != 0:
            buyable.add(pid)
        if pid in owned or pid in buyable:
            players[pid] = squad.Candidate(pid, name, team, pos, cost, 0)
    points = {}
    for week, pid, xp in conn.execute(
        """SELECT gameweek, element_id, expected_points FROM projection
           WHERE snapshot_id=? AND model_version=? AND gameweek>=? AND gameweek<?""",
        (holding.snapshot_id, version, start, start + horizon),
    ):
        if pid in players:
            points.setdefault(week, {})[pid] = xp
    if not points or sorted(points) != list(range(start, start + len(points))):
        return None
    if not owned <= players.keys() or any(
        row.keys() != players.keys() for row in points.values()
    ):
        return None
    scores = {
        w: {i: xp + (stance.bonus(i) if xp > 0 else 0) for i, xp in row.items()}
        for w, row in points.items()
    }
    row = conn.execute(
        "SELECT settings FROM game_config ORDER BY captured_at DESC LIMIT 1"
    ).fetchone()
    rules = json.loads(row[0] or "{}") if row else {}
    return Market(
        holding,
        players,
        points,
        scores,
        buyable,
        1 + rules.get("max_extra_free_transfers", 4),
        rules.get("transfers_cap", 15),
    )


def eligible(holding, week, start=None):
    """Check the account window, including the ban on consecutive Free Hits."""
    blocked = set()
    if start == week:
        if holding.unlimited:
            blocked.update(("wildcard", "freehit"))
        if holding.previous_free_hit or (
            holding.transfers_made and not holding.restored_sales
        ):
            blocked.add("freehit")
    if any(c.name == "freehit" and c.played_in == week - 1 for c in holding.chips):
        blocked.add("freehit")
    return {
        c.name
        for c in holding.chips
        if c.name in held.CHIP_TITLES and c.evaluable(week) and c.name not in blocked
    }


def select_squad(
    model, market, week, previous, discounts, boost, triple, owned, budget_limit
):
    players = market.players
    team, xi, captain, extra, reserves = {}, {}, {}, {}, {}
    budget = []
    retained = {}
    for i, player in players.items():
        score = market.scores[week][i]
        team[i] = model.variable(binary=True)
        xi[i] = model.variable(score, binary=True)
        captain[i] = model.variable(score)
        model.constrain([(xi[i], 1), (team[i], -1)], high=0)
        model.constrain([(captain[i], 1), (xi[i], -1)], high=0)
        if triple is not None:
            extra[i] = model.variable(score)
            model.constrain([(extra[i], 1), (captain[i], -1)], high=0)
        if boost is not None:
            reserves[i] = model.variable(score)
            model.constrain([(reserves[i], 1), (xi[i], 1), (team[i], -1)], high=0)
        if i not in market.buyable:
            if previous:
                model.constrain([(team[i], 1), (previous[i], -1)], high=0)
            elif i not in owned:
                model.constrain([(team[i], 1)], high=0)
        budget.append((team[i], player.cost))
        if i in discounts:
            # Selling an appreciated player loses the right to keep him at sale value.
            premium, prior = discounts[i]
            keep = model.variable()
            retained[i] = premium, keep
            model.constrain([(keep, 1), (team[i], -1)], high=0)
            if prior is not None:
                model.constrain([(keep, 1), (prior, -1)], high=0)
            budget.append((keep, -premium))
    model.constrain(budget, high=budget_limit)
    for pos, count in squad.SQUAD_SHAPE.items():
        group = [i for i, p in players.items() if p.element_type == pos]
        model.constrain([(team[i], 1) for i in group], count, count)
        model.constrain(
            [(xi[i], 1) for i in group], [0, 1, 3, 2, 1][pos], 1 if pos == 1 else count
        )
    model.constrain([(x, 1) for x in xi.values()], 11, 11)
    model.constrain([(x, 1) for x in captain.values()], 1, 1)
    if extra:
        model.constrain([(x, 1) for x in extra.values()] + [(triple, -1)], 0, 0)
    if reserves:
        for keeper, count in [(True, 1), (False, 3)]:
            model.constrain(
                [
                    (x, 1)
                    for i, x in reserves.items()
                    if (players[i].element_type == 1) == keeper
                ]
                + [(boost, -count)],
                0,
                0,
            )
    return team, xi, retained


def enforce_club_limit(model, market, team, count, owned, prior_exemption):
    """An inherited fourth player can stay only until the first transfer."""
    limit = market.holding.team_limit
    exemption = None
    for club in {p.team_id for p in market.players.values()}:
        members = [i for i, p in market.players.items() if p.team_id == club]
        terms = [(team[i], 1) for i in members]
        excess = len(owned.keys() & set(members)) - limit
        if excess > 0:
            if exemption is None:
                exemption = model.variable(binary=True)
                model.constrain([(count, 1), (exemption, 15)], high=15)
                if prior_exemption is not None:
                    model.constrain([(exemption, 1), (prior_exemption, -1)], high=0)
            terms.append((exemption, -excess))
        model.constrain(terms, high=limit)
    return exemption


def retained_discounts(market, owned):
    return {
        i: (market.players[i].cost - sale, None)
        for i, sale in owned.items()
        if market.players[i].cost > sale
    }


def solve_calendar(market, free_hit, first_chip, deferred=None):
    """Fix the temporary squad date. Its ownership and transfer balance never carry over."""
    model = Model()
    holding = market.holding
    owned = {p.element_id: p.selling_price for p in holding.players}
    discounts = retained_discounts(market, owned)
    budget_limit = holding.budget
    exemption = None
    start = market.weeks[0]
    transfer_chip = first_chip in ("freehit", "wildcard") or free_hit == start
    opening = holding.opening_allowance
    initial = (
        opening if transfer_chip and opening is not None else holding.free_transfers
    )
    # Already-paid hits are constant across ordinary options. Transfer chips erase them.
    paid_before = max(0, holding.transfers_made - opening) if opening is not None else 0
    price = holding.transfer_cost or moves.DEFAULT_HIT
    balance = model.variable(maximum=initial)
    model.constrain([(balance, 1)], initial, initial)
    previous, weekly, uses = {}, {}, {}
    for week in market.weeks:
        current = week == market.weeks[0]
        temporary = week == free_hit
        choices = eligible(holding, week, start) - {"freehit"}
        if current and first_chip != "any":
            choices = {first_chip} if first_chip and not temporary else set()
        flags = {}
        if not temporary:
            for chip in sorted(choices):
                flag = model.variable(-0.00001, binary=True)
                flags[chip] = flag
                uses.setdefault(chip, []).append(flag)
            model.constrain(
                [(x, 1) for x in flags.values()],
                int(current and first_chip != "any" and bool(flags)),
                1,
            )
        team, xi, retained = select_squad(
            model,
            market,
            week,
            previous,
            discounts,
            flags.get("bboost"),
            flags.get("3xc"),
            owned,
            budget_limit,
        )
        weekly[week] = team, xi, flags
        arrivals = []
        for i in team:
            if not previous:
                if i not in owned:
                    arrivals.append((team[i], 1))
            else:
                buy = model.variable()
                model.constrain([(buy, 1), (previous[i], 1), (team[i], -1)], low=0)
                if temporary or "wildcard" in flags:
                    model.constrain([(buy, 1), (team[i], -1)], high=0)
                    model.constrain([(buy, 1), (previous[i], 1)], high=1)
                arrivals.append((buy, 1))
        count = model.variable(-0.00001, maximum=15)
        model.constrain(arrivals + [(count, -1)], 0, 0)
        # A proposed transfer chip has to be confirmed with a real transfer.
        if not (current and holding.active_transfer_chip):
            if temporary:
                model.constrain([(count, 1)], low=1)
            elif "wildcard" in flags:
                model.constrain([(count, 1), (flags["wildcard"], -1)], low=0)
        current_exemption = enforce_club_limit(
            model, market, team, count, owned, exemption
        )
        if temporary:
            if current and holding.restored_sales:
                owned = holding.restored_sales
                discounts = retained_discounts(market, owned)
                budget_limit = holding.restored_bank + sum(owned.values())
            continue
        exemption = current_exemption
        if current and holding.unlimited:
            # First deadline of a new entry. No hit, one transfer next week.
            balance = model.variable()
            previous, discounts = team, retained
            continue
        limit = holding.remaining_transfers if current else market.transfer_limit
        wildcard = [(flags["wildcard"], 1)] if "wildcard" in flags else []
        waived = [(x, -15) for x, _ in wildcard]
        model.constrain([(count, 1)] + waived, high=15 if limit is None else limit)
        paid = model.variable(-price, maximum=15)
        model.constrain([(count, 1), (balance, -1), (paid, -1)] + waived, high=0)
        # A larger free balance can only help. These upper bounds implement rollover,
        # with no extra free transfer earned in a wildcard week.
        following = model.variable(maximum=market.bank_limit)
        change = [(following, 1), (balance, -1)]
        model.constrain(change + wildcard, high=1)
        model.constrain(change + [(count, 1), (paid, -1)] + waived, high=1)
        balance, previous, discounts = following, team, retained
    for name, columns in uses.items():
        model.constrain([(x, 1) for x in columns], high=1)
        if deferred:
            for x in columns:
                model.cost[x] += deferred.get(name, 0)
    solution = model.solve()
    if solution is None:
        return None
    result = []
    free = holding.free_transfers
    permanent = {p.element_id for p in holding.players}
    for week, (team, xi, flags) in weekly.items():
        chip = (
            "freehit"
            if week == free_hit
            else next((name for name, x in flags.items() if solution[x] > 0.5), None)
        )
        chosen = {i for i, x in team.items() if solution[x] > 0.5}
        starters = {i for i, x in xi.items() if solution[x] > 0.5}
        scores = market.scores[week]
        if chip == "bboost":
            starters = {
                p.element_id
                for p in squad.best_xi(
                    [
                        squad.Candidate(
                            i, "", 0, market.players[i].element_type, 0, scores[i]
                        )
                        for i in chosen
                    ]
                )
            }
        captain, vice = sorted(starters, key=lambda i: (-scores[i], i))[:2]
        outgoing, incoming = permanent - chosen, chosen - permanent
        charged = chip not in ("freehit", "wildcard")
        hits = max(0, len(incoming) - free) * price if charged else 0
        following = (
            min(market.bank_limit, max(0, free - len(incoming)) + 1)
            if charged
            else free
        )
        if week == start:
            if not charged:
                following = initial
            elif holding.unlimited:
                hits, following = 0, 1
            else:
                hits += paid_before * price
        scoring = sorted(chosen if chip == "bboost" else starters) + [captain] * (
            1 + (chip == "3xc")
        )
        result.append(
            dict(
                week=week,
                chip=chip,
                free=free,
                following=following,
                hits=hits,
                outgoing=sorted(outgoing),
                incoming=sorted(incoming),
                xi=sorted(starters),
                bench=sorted(
                    chosen - starters,
                    key=lambda i: (
                        market.players[i].element_type != 1,
                        -market.points[week][i],
                    ),
                ),
                captain=captain,
                vice=vice,
                xp=sum(market.points[week][i] for i in scoring) - hits,
                score=sum(scores[i] for i in scoring) - hits,
            )
        )
        if chip != "freehit":
            permanent = chosen
        elif week == start and holding.restored_sales:
            permanent = set(holding.restored_sales)
        free = following
    return result


def compare(market, deferred=None, *, best_only=False):
    holding = market.holding
    start = market.weeks[0]
    active = next((c.name for c in holding.chips if c.status == "active"), None)
    options = [active] if active else [None, *sorted(eligible(holding, start, start))]
    if best_only and not active and not holding.transfers_made:
        options = ["any"]
    plans = {}
    for first in options:
        dates = [None] + [
            w for w in market.weeks[1:] if "freehit" in eligible(holding, w)
        ]
        if first == "any" and "freehit" in eligible(holding, start, start):
            dates.append(start)
        if first == "freehit":
            dates = [start]
        for date in dates:
            weeks = solve_calendar(market, date, first, deferred)
            if weeks is None:
                continue
            score = sum(w["score"] - (deferred or {}).get(w["chip"], 0) for w in weeks)
            if first not in plans or score > plans[first][0] + 1e-7:
                plans[first] = score, weeks
    if best_only and plans:
        return {"any": max(plans.values(), key=lambda plan: plan[0])}
    return plans


def future_values(conn, market, version):
    """Approximate the value of retaining a chip beyond the explicit horizon."""
    from . import chips

    end = market.weeks[-1]
    if not any(c.evaluable(end + 1) for c in market.holding.chips):
        return {}
    return {
        v.state.name: max([0] + [x.value for x in v.values if x.gameweek > end])
        for v in chips.evaluate(conn, market.weeks[0], version, market.holding)
        if v.evaluated
    }
