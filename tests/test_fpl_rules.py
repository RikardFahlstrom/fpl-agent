"""Cross-check the planner against the 2026/27 rules in docs/FPL_RULES.md."""

import unittest
from dataclasses import replace
from datetime import datetime, timezone

from fpl_agent.engine import held, storage, strategy, warehouse
from test_brief import Warehouse
from test_strategy import market_for


class TransferRules(unittest.TestCase):
    def test_paid_transfers_are_counted_once_and_transfer_chips_erase_hits(self):
        market = market_for(["wildcard", "freehit", "3xc"], free=0)
        market.holding = replace(
            market.holding,
            opening_allowance=2,
            transfers_made=4,
            restored_bank=0,
            restored_sales={p.element_id: 50 for p in market.holding.players},
        )
        plans = strategy.compare(market)
        for chip in (None, "3xc"):
            first = plans[chip][1][0]
            self.assertEqual((first["hits"], first["following"]), (8, 1))
        for chip in ("wildcard", "freehit"):
            first = plans[chip][1][0]
            self.assertEqual((first["hits"], first["following"]), (0, 2))

    def test_earlier_purchases_disappear_and_original_cash_returns_after_free_hit(self):
        market = market_for(["freehit"], free=0)
        # Player 1 replaced player 16 before activation. Returning to the original
        # goalkeeper and bank lets us afford the 60-cost forward next week.
        market.holding = replace(
            market.holding,
            opening_allowance=1,
            transfers_made=1,
            restored_bank=10,
            restored_sales={i: 50 for i in range(2, 17)},
        )
        market.players[30] = replace(market.players[30], cost=60)
        market.points[2].update({16: 20, 30: 20})
        first, second = strategy.compare(market)["freehit"][1]
        self.assertEqual(first["following"], 1)
        self.assertEqual(second["incoming"], [30])
        self.assertIn(16, second["xi"])
        self.assertEqual(second["hits"], 0)

    def test_no_invented_free_hit_reversion_when_purchase_basis_missing(self):
        market = market_for(["freehit"])
        market.holding = replace(market.holding, transfers_made=1, opening_allowance=2)
        self.assertNotIn("freehit", strategy.compare(market))

    def test_free_hit_banned_across_reset_but_playable_in_week_21(self):
        market = market_for(free=2)
        market.points = market.scores = {
            w + 19: row for w, row in market.points.items()
        }
        market.holding = replace(
            market.holding,
            previous_free_hit=True,
            chips=(held.ChipState("freehit", "available", 20, 38, None),),
        )
        market.points[21].update({i: 12 for i in range(16, 31)})
        plans = strategy.compare(market)
        self.assertNotIn("freehit", plans)
        self.assertEqual(plans[None][1][1]["chip"], "freehit")

    def test_first_chip_set_includes_19_and_excludes_20(self):
        market = market_for()
        market.points = market.scores = {
            w + 18: row for w, row in market.points.items()
        }
        market.holding = replace(
            market.holding,
            chips=(
                held.ChipState("3xc", "available", 1, 19, None),
                held.ChipState("bboost", "unavailable", 20, 38, None),
            ),
        )
        market.points[20][1] = 100
        self.assertEqual(
            [row["chip"] for row in strategy.compare(market)[None][1]], [None, None]
        )
        self.assertIn("3xc", strategy.compare(market))

    def test_first_deadline_has_unlimited_moves_and_one_free_next_week(self):
        market = market_for(["freehit", "wildcard"], free=15)
        market.holding = replace(market.holding, unlimited=True, remaining_transfers=0)
        market.points[1].update({i: 15 for i in range(16, 31)})
        plans = strategy.compare(market)
        self.assertEqual(list(plans), [None])
        first = plans[None][1][0]
        self.assertGreaterEqual(len(first["incoming"]), 11)
        self.assertEqual((first["hits"], first["following"]), (0, 1))

    def test_inherited_fourth_club_member_can_roll_but_must_leave_on_next_move(self):
        market = market_for(free=2)
        for i in (1, 2, 3, 4):
            market.players[i] = replace(market.players[i], team_id=1)
        market.holding = replace(market.holding, remaining_transfers=0)
        market.points[2][30] = 20
        first, second = strategy.compare(market)[None][1]
        self.assertFalse(first["incoming"])
        self.assertIn(30, second["incoming"])
        self.assertTrue(set(second["outgoing"]) & {1, 2, 3, 4})


class CaptureRules(unittest.TestCase):
    def setUp(self):
        self.conn = storage.connect(":memory:")
        self.addCleanup(self.conn.close)

    def test_future_published_deadline_beats_shifted_opening_fixture(self):
        storage.create_snapshot(
            self.conn,
            {
                "events": [
                    {"id": 19, "is_next": True},
                    {"id": 20, "deadline_time": "2027-01-05T18:00:00Z"},
                ]
            },
        )
        self.assertEqual(
            warehouse.deadline(self.conn, 20),
            datetime(2027, 1, 5, 18, tzinfo=timezone.utc),
        )

    def test_prior_purchase_basis_uses_current_prices_and_rounds_down(self):
        w = Warehouse(self.conn).healthy()
        old = [
            {"element": i, "purchase_price": 75, "position": i, "selling_price": 75}
            for i in range(1, 16)
        ]
        storage.record_my_team(
            self.conn,
            w.snapshot_id,
            1,
            {"picks": old, "transfers": {"limit": 2, "made": 0}},
        )
        w.snapshot()
        w.player_snapshots()
        self.conn.execute("UPDATE player_snapshot SET now_cost=78 WHERE element_id=1")
        storage.record_my_team(
            self.conn,
            w.snapshot_id,
            1,
            {"picks": old, "transfers": {"limit": 2, "made": 3, "bank": 0, "cost": 4}},
            {"picks": old, "entry_history": {"bank": 3}},
        )
        team = held.read(self.conn, warehouse.latest(self.conn))
        self.assertEqual(
            (team.free_transfers, team.opening_allowance, team.transfers_made),
            (0, 2, 3),
        )
        self.assertEqual(team.restored_bank, 3)
        self.assertEqual(team.restored_sales[1], 76)
        self.assertEqual(team.restored_sales[2], 50)
