"""Small markets where the correct multi-week answer can be checked directly."""

import itertools
import unittest
from dataclasses import replace

from fpl_agent.engine import forecast_inputs, held, squad, strategy


def market_for(chips=(), free=1, weeks=2):
    positions = [pos for pos, count in squad.SQUAD_SHAPE.items() for _ in range(count)]
    players = {
        i: squad.Candidate(i, str(i), i, pos, 50, 1)
        for i, pos in enumerate(positions * 2, 1)
    }
    owned = tuple(
        held.HeldPlayer(i, str(i), i, players[i].element_type, i, 50, 1)
        for i in range(1, 16)
    )
    states = tuple(held.ChipState(name, "available", 1, weeks, None) for name in chips)
    team = held.HeldSquad(1, owned, 0, free, 4, states, 3)
    points = {w: {i: 1.0 for i in players} for w in range(1, weeks + 1)}
    return strategy.Market(team, players, points, points, set(players), 5, 15)


class CalendarTests(unittest.TestCase):
    def test_free_hit_rebuilds_and_reverts_with_saved_free_transfers(self):
        market = market_for(["freehit"], free=3)
        market.points[1].update({i: 9 for i in range(16, 31)})
        market.points[2].update({i: 8 for i in range(1, 16)})
        score, (first, second) = strategy.compare(market)["freehit"]
        self.assertEqual(score, 12 * (9 + 8))
        self.assertTrue(all(i > 15 for i in first["xi"]))
        self.assertEqual(first["hits"], 0)
        self.assertEqual(second["free"], 3)
        self.assertEqual(second["incoming"], [])
        self.assertTrue(all(i <= 15 for i in second["xi"]))

    def test_wildcard_can_change_every_slot_and_persists(self):
        market = market_for(["wildcard", "bboost"], free=2)
        for points in market.points.values():
            points.update({i: 10 for i in range(16, 31)})
        score, (first, second) = strategy.compare(market)["wildcard"]
        self.assertEqual(score, 280)
        self.assertEqual(len(first["incoming"]), 15)
        self.assertEqual(second["chip"], "bboost")
        self.assertEqual(second["free"], 2)
        self.assertEqual(second["hits"], 0)

    def test_expiring_small_gain_beats_zero_and_only_one_chip_per_week(self):
        market = market_for(["3xc", "bboost"], weeks=2)
        market.points[2][4] = 2
        score, path = max(strategy.compare(market).values(), key=lambda plan: plan[0])
        self.assertEqual([w["chip"] for w in path], ["bboost", "3xc"])
        self.assertEqual(score, 16 + 14 + 2)

    def test_unused_chip_can_be_more_valuable_outside_horizon(self):
        market = market_for(["3xc"])
        plans = strategy.compare(market, {"3xc": 2})
        self.assertGreater(plans[None][0], plans["3xc"][0])
        self.assertTrue(all(not w["chip"] for w in plans[None][1]))

    def test_bank_cap_and_full_hits(self):
        market = market_for(free=5, weeks=3)
        market.points[3].update({i: 15 for i in range(16, 31)})
        market.holding = replace(market.holding, remaining_transfers=0)
        first, second, third = strategy.compare(market)[None][1]
        self.assertEqual(first["following"], 5)
        self.assertEqual(first["incoming"], [])
        for row in (second, third):
            self.assertEqual(
                row["hits"], 4 * max(0, len(row["incoming"]) - row["free"])
            )
        self.assertGreater(second["hits"] + third["hits"], 0)

    def test_all_counts_match_exhaustive_search_of_two_week_forward_market(self):
        market = market_for(free=0)
        market.players = {i: p for i, p in market.players.items() if i <= 15 or i >= 28}
        market.points[1].update({13: 5, 14: 3, 15: 4, 28: 10, 29: 10, 30: 9})
        market.points[2].update({13: 12, 14: 2, 15: 4, 28: 3, 29: 11, 30: 1})
        trios = list(map(set, itertools.combinations([13, 14, 15, 28, 29, 30], 3)))

        def value(week, trio):
            points = [market.points[week][i] for i in trio]
            return 8 + sum(points) + max(points)

        brute = max(
            value(1, a)
            - 4 * len(a - {13, 14, 15})
            + value(2, b)
            - 4 * max(0, len(b - a) - 1)
            for a in trios
            for b in trios
        )
        score, path = strategy.compare(market)[None]
        self.assertEqual(score, brute)
        self.assertGreater(len(path[0]["incoming"]), 1)

    def test_fixture_strength_uses_opponent_and_venue(self):
        fixtures = {
            1: [
                dict(home=True, opponent=2, difficulty=3),
                dict(home=False, opponent=3, difficulty=3),
            ]
        }
        forecast_inputs.fixture_factors(fixtures, {2: 0.8, 3: 2}, {2: 2, 3: 0.9})
        home, away = fixtures[1]
        self.assertGreater(home["attack"], away["attack"])
        self.assertLess(home["concede"], away["concede"])


class ReplayTests(unittest.TestCase):
    def test_incomplete_actuals_cannot_score_a_finished_round(self):
        from fpl_agent.engine import backtest, storage
        from test_brief import Warehouse

        conn = storage.connect(":memory:")
        self.addCleanup(conn.close)
        Warehouse(conn).healthy()
        conn.execute("UPDATE fixture SET finished=1")
        conn.execute("DELETE FROM player_gameweek")
        self.assertEqual(backtest.scoreable_weeks(conn), set())

    def test_replay_and_full_comparison_choose_the_same_score(self):
        market = market_for(["3xc", "bboost", "freehit"], free=0, weeks=3)
        market.points[1][29] = 8
        market.points[2][4] = 9
        market.points[3][11] = 5
        full = strategy.compare(market)
        replay = strategy.compare(market, best_only=True)
        self.assertEqual(max(score for score, _ in full.values()), replay["any"][0])

    def test_sale_discount_cannot_be_reused_after_a_transfer(self):
        market = market_for(free=2)
        market.players[1] = replace(market.players[1], cost=80)
        market.points[1][16] = 15
        market.points[2][1] = 30
        market.points[2][2] = 20
        # The two keepers cost 50 each to retain. The first would cost 80 to buy back.
        _, (first, second) = strategy.compare(market)[None]
        self.assertNotIn(1, first["outgoing"])
        self.assertIn(1, second["xi"])
