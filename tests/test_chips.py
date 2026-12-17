"""Chips: what FPL says you hold, the window they define, and the captain pick.

Tested through the seeded warehouse the brief tests use, plus the pure functions over
values (`held.chip_states`, `window_end`, `captain_line`) with hand-built inputs.
"""

import json
import unittest

from fpl_agent.engine import chips, held, projection, storage, warehouse
from fpl_agent.engine.projection import MODEL_VERSION

from test_brief import GAMEWEEK, Warehouse
from test_projection import SeedMixin

# A real payload shape: two sets, first set to GW19, wildcard played in GW3.
FIRST_SET = [
    {"chip_type": "team", "name": "bboost", "played_by_entry": [], "start_event": 1,
     "status_for_entry": "available", "stop_event": 19},
    {"chip_type": "team", "name": "3xc", "played_by_entry": [], "start_event": 1,
     "status_for_entry": "available", "stop_event": 19},
    {"chip_type": "transfer", "name": "wildcard", "played_by_entry": [3],
     "start_event": 2, "status_for_entry": "played", "stop_event": 19},
    {"chip_type": "transfer", "name": "freehit", "played_by_entry": [],
     "start_event": 2, "status_for_entry": "available", "stop_event": 19},
]
SECOND_SET = [dict(c, played_by_entry=[], start_event=20, stop_event=38,
                   status_for_entry="available") for c in FIRST_SET]


class ChipStateTests(unittest.TestCase):

    def test_the_payload_is_read_as_states_with_their_windows(self):
        states = {s.name: s for s in held.chip_states(json.dumps(FIRST_SET))}
        self.assertEqual(set(states), {"bboost", "3xc", "wildcard", "freehit"})
        self.assertEqual(states["wildcard"].status, "played")
        self.assertEqual(states["wildcard"].played_in, 3)
        self.assertEqual((states["bboost"].start_event, states["bboost"].stop_event), (1, 19))

    def test_only_an_available_chip_inside_its_window_is_evaluable(self):
        first = {s.name: s for s in held.chip_states(json.dumps(FIRST_SET))}
        self.assertTrue(first["bboost"].evaluable(5))
        self.assertFalse(first["wildcard"].evaluable(5))           # played
        self.assertFalse(first["bboost"].evaluable(20))            # expired
        second = held.chip_states(json.dumps(SECOND_SET))[0]
        self.assertFalse(second.evaluable(5))                      # not open yet
        self.assertTrue(second.evaluable(20))

    def test_states_are_described_in_the_readers_words(self):
        first = {s.name: s for s in held.chip_states(json.dumps(FIRST_SET))}
        self.assertEqual(first["wildcard"].describe(5), "played in GW3")
        self.assertEqual(first["bboost"].describe(5), "available")
        self.assertEqual(first["bboost"].describe(20), "expired")
        second = held.chip_states(json.dumps(SECOND_SET))[0]
        self.assertEqual(second.describe(5), "not until GW20")

    def test_the_window_end_is_the_wall_of_the_set_in_play(self):
        both = held.chip_states(json.dumps(FIRST_SET + SECOND_SET))
        self.assertEqual(chips.window_end(both, 5), 19)
        self.assertEqual(chips.window_end(both, 20), 38)
        self.assertEqual(chips.window_end(both, 19), 19)
        # a set with every chip played still defines the range
        played = [held.ChipState("bboost", "played", 1, 19, 4)]
        self.assertEqual(chips.window_end(played, 5), 19)

    def test_garbage_and_nothing_read_as_no_chips(self):
        self.assertEqual(held.chip_states(None), ())
        self.assertEqual(held.chip_states("not json"), ())
        self.assertEqual(held.chip_states('{"name": "bboost"}'), ())
        self.assertIsNone(chips.window_end([], 5))


class ChipWindowProjectionTests(SeedMixin, unittest.TestCase):
    """`project --chips` fills every week to the wall, once, and only with a squad."""

    def _with_chips(self, conn, stop=8):
        payload = [dict(c, stop_event=stop) for c in FIRST_SET]
        storage.record_my_team(conn, 1, 1, {
            "picks": [{"element": 1, "position": 1, "multiplier": 2, "is_captain": True,
                       "is_vice_captain": False, "selling_price": 90,
                       "purchase_price": 90}],
            "transfers": {"bank": 0, "value": 90, "limit": 1, "made": 0, "cost": 4},
            "chips": payload})
        storage.upsert_fixtures(conn, [{
            "id": 10 + gw, "event": gw, "team_h": 1, "team_a": 2, "team_h_difficulty": 3,
            "team_a_difficulty": 3, "team_h_score": None, "team_a_score": None,
            "kickoff_time": None, "finished": False} for gw in range(4, 39)])
        conn.commit()

    def test_it_projects_from_the_target_to_the_walls_gameweek(self):
        conn = self._seed()
        self.addCleanup(conn.close)
        self._with_chips(conn, stop=8)
        self.assertEqual(projection.project_chip_window(conn), (3, 8))
        weeks = [r[0] for r in conn.execute(
            "SELECT DISTINCT gameweek FROM projection ORDER BY gameweek")]
        self.assertEqual(weeks, [3, 4, 5, 6, 7, 8])

    def test_weeks_the_horizon_already_wrote_are_not_redone(self):
        conn = self._seed()
        self.addCleanup(conn.close)
        self._with_chips(conn, stop=6)
        projection.project_horizon(conn, 3, weeks=3)
        before = {r[0]: r[1] for r in conn.execute(
            "SELECT gameweek, id FROM projection WHERE element_id = 1")}
        projection.project_chip_window(conn)
        after = {r[0]: r[1] for r in conn.execute(
            "SELECT gameweek, id FROM projection WHERE element_id = 1")}
        self.assertEqual({gw: after[gw] for gw in before}, before)    # same row ids
        self.assertEqual(sorted(after), [3, 4, 5, 6])

    def test_no_squad_means_no_chips_and_nothing_projected(self):
        conn = self._seed()
        self.addCleanup(conn.close)
        self.assertIsNone(projection.project_chip_window(conn))
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM projection").fetchone()[0], 0)

    def test_the_wall_is_capped_by_the_last_fixture_recorded(self):
        conn = self._seed()
        self.addCleanup(conn.close)
        self._with_chips(conn, stop=38)
        conn.execute("DELETE FROM fixture WHERE event > 6")
        conn.commit()
        self.assertEqual(projection.project_chip_window(conn), (3, 6))


class CaptainTests(unittest.TestCase):

    def setUp(self):
        self.conn = storage.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.warehouse = Warehouse(self.conn).healthy(better=(4, 7))
        self.conn.commit()

    def picks(self):
        return chips.captain_picks(self.conn, GAMEWEEK, MODEL_VERSION,
                                   held.read(self.conn, warehouse.latest(self.conn)))

    def test_the_xi_is_ranked_by_the_gameweeks_projection(self):
        picks = self.picks()
        self.assertEqual([p.element_id for p in picks[:2]], [4, 7])
        self.assertEqual(len(picks), 11)                    # the bench is not a captain
        self.assertEqual(picks[0].xp, 2.0)

    def test_the_line_names_the_pick_the_runner_up_and_where_the_armband_is(self):
        self.conn.execute("UPDATE my_squad SET multiplier = 2 WHERE element_id = 1")
        self.conn.commit()
        line = chips.captain_line(self.picks())
        self.assertIn("P4 (C04), 2.0 xP; next P7 2.0", line)
        self.assertIn("armband is on P1 (1.0)", line)

    def test_the_line_says_when_the_armband_is_already_right(self):
        self.conn.execute("UPDATE my_squad SET multiplier = 2 WHERE element_id = 4")
        self.conn.commit()
        self.assertIn("armband already on him", chips.captain_line(self.picks()))

    def test_no_projection_is_not_evaluated_rather_than_a_guess(self):
        self.conn.execute("DELETE FROM projection")
        self.conn.commit()
        self.assertEqual(self.picks(), [])
        self.assertIn("not evaluated", chips.captain_line([]))

    def test_a_pick_carries_its_fixture_and_what_the_xp_is_made_of(self):
        # The fixture helper plays club 1 at home to club 2 twice - a double gameweek;
        # P1 is club 1, P2 club 2.
        p1 = next(p for p in self.picks() if p.element_id == 1)
        p2 = next(p for p in self.picks() if p.element_id == 2)
        self.assertEqual(p1.opponents, ("C02 at home", "C02 at home"))
        self.assertEqual(p2.opponents, ("C01 away", "C01 away"))
        self.assertIsInstance(p1.components, dict)

    def test_why_names_the_fixture_the_sources_and_the_gaps(self):
        picks = [
            chips.Pick(1, "Saka", "ARS", 5.1, 1, False, ("BHA away",), (3,),
                       {"appearance": 1.8, "goals": 2.0, "assists": 0.1,
                        "bonus": 0.5, "clean_sheet": 0.45}),
            chips.Pick(2, "Barry", "EVE", 4.9, 1, False, ("IPS at home",), (2,), {}),
            chips.Pick(3, "Isak", "LIV", 4.6, 1, True, (), (), {}),
        ]
        why = chips.captain_why(picks)
        self.assertIn("Saka faces BHA away (difficulty 3)", why)
        self.assertIn("2.0 from goals, 0.5 from bonus, 0.5 from clean sheet", why)
        self.assertNotIn("assists", why)                   # under the floor
        self.assertIn("Barry is 0.2 behind, Isak 0.5 behind", why)
        self.assertIn("coin flip", why)
        short = chips.captain_why(picks, short=True)
        self.assertTrue(short.endswith("from clean sheet."), short)
        self.assertNotIn("Barry", short)

    def test_why_says_when_moving_the_armband_is_worth_it(self):
        picks = [chips.Pick(1, "Saka", "ARS", 6.0, 1, False),
                 chips.Pick(2, "Isak", "LIV", 4.5, 1, True)]
        why = chips.captain_why(picks)
        self.assertIn("Isak is 1.5 behind, so moving the armband is worth doing", why)
        self.assertEqual(chips.captain_why([]), "")


if __name__ == "__main__":
    unittest.main()


# --------------------------------------------------------------------------
# Values and verdicts
# --------------------------------------------------------------------------

def value(gw, v, note="x"):
    return chips.ChipValue(gw, v, note)


BB = held.ChipState("bboost", "available", 1, 19, None)
TC = held.ChipState("3xc", "available", 1, 19, None)


class CalendarTests(unittest.TestCase):
    def test_save_the_last_week_for_the_chip_that_benefits_more(self):
        bench = chips.decide(BB, [value(18, 8), value(19, 9)], 18)
        captain = chips.decide(TC, [value(18, 7), value(19, 12)], 18)
        self.assertEqual(chips.plan_chip_weeks([captain, bench], {"bboost": 8, "3xc": 7}, 18),
                         {"bboost": 18, "3xc": 19})

    def test_expiry_uses_a_positive_chip_below_the_bar_but_never_a_loss(self):
        captain = chips.decide(TC, [value(19, 4), value(20, 20)], 19)
        self.assertTrue(captain.play_now)
        self.assertEqual(chips.plan_chip_weeks([captain], {"3xc": 4}, 19), {"3xc": 19})
        self.assertEqual(chips.plan_chip_weeks([captain], {"3xc": -1}, 19), {})

    def test_incomplete_projections_do_not_imply_expiry(self):
        captain = chips.decide(TC, [value(5, 6)], 5)
        self.assertEqual(chips.plan_chip_weeks([captain], {"3xc": 6}, 5), {})


class DecideTests(unittest.TestCase):
    """Play now needs both gates: the bar, and best-of-window within the band."""

    def test_under_the_bar_is_hold_even_when_this_week_is_the_best(self):
        v = chips.decide(BB, [value(5, 11.7), value(6, 9.8), value(7, 8.9)], 5)
        self.assertFalse(v.play_now)
        self.assertIn("under the 15 bar", v.reason)
        self.assertIn("no week to GW7 clears it either", v.reason)
        self.assertEqual(v.short, "hold (+11.7, bar 15)")

    def test_the_summary_names_the_best_week_even_when_it_is_under_the_bar(self):
        verdict = chips.decide(BB, [value(5, 11.0), value(9, 13.0)], 5)
        self.assertIn("hold", chips.chips_line([verdict], 5))
        self.assertIn("best projected: GW9, provisional", chips.chips_line([verdict], 5))

    def test_a_later_week_over_the_bar_is_named_as_the_hold_target(self):
        v = chips.decide(BB, [value(5, 11.7), value(6, 9.8), value(9, 16.2, "double")], 5)
        self.assertFalse(v.play_now)
        self.assertIn("GW9 clears it (+16.2, double)", v.reason)
        self.assertEqual(v.short, "hold for GW9 (+16.2 vs +11.7 now)")

    def test_over_the_bar_and_the_best_week_is_play_now(self):
        v = chips.decide(BB, [value(5, 16.0, "bench"), value(6, 9.8), value(7, 8.9)], 5)
        self.assertTrue(v.play_now)
        self.assertIn("play now: +16.0 (bench) clears the 15 bar, the best of the 3 weeks",
                      v.reason)
        self.assertEqual(v.short, "PLAY NOW (+16.0, bar 15)")

    def test_over_the_bar_and_within_the_band_of_the_best_is_play_now(self):
        # 16.0 is within 15% of 18.0: ties go to now, because the set has a wall.
        v = chips.decide(BB, [value(5, 16.0), value(6, 18.0), value(7, 8.9)], 5)
        self.assertTrue(v.play_now)
        self.assertIn("within 15% of GW6 (+18.0)", v.reason)

    def test_over_the_bar_but_a_clearly_better_week_is_hold(self):
        v = chips.decide(BB, [value(5, 16.0), value(6, 22.0, "double"), value(7, 8.9)], 5)
        self.assertFalse(v.play_now)
        self.assertIn("hold for GW6: +22.0 (double) against +16.0 now", v.reason)

    def test_no_projection_for_this_week_is_not_evaluated(self):
        v = chips.decide(BB, [value(6, 9.8)], 5)
        self.assertFalse(v.evaluated)
        self.assertIn("not evaluated", v.reason)

    def test_the_bar_is_per_chip(self):
        self.assertTrue(chips.decide(TC, [value(5, 9.5, "Haaland, 2 fixtures")], 5).play_now)
        self.assertFalse(chips.decide(BB, [value(5, 9.5)], 5).play_now)


class ValueTests(unittest.TestCase):

    def setUp(self):
        self.conn = storage.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.warehouse = Warehouse(self.conn).healthy()
        self.conn.commit()

    def project(self, gameweek, element_id, xp, fixtures=1):
        self.conn.execute(
            """INSERT OR REPLACE INTO projection
               (snapshot_id, gameweek, element_id, model_version, expected_points,
                p_start, expected_minutes, fixture_count, components, created_at)
               VALUES (?,?,?,?,?,0.9,80,?,'{}','now')""",
            (self.warehouse.snapshot_id, gameweek, element_id, MODEL_VERSION, xp, fixtures))
        self.conn.commit()

    def by_week(self, first=GAMEWEEK, last=GAMEWEEK + 2):
        return chips.squad_projections(self.conn, self.warehouse.snapshot_id,
                                       MODEL_VERSION,
                                       [p.element_id for p in self.held().players],
                                       first, last)

    def test_bench_boost_is_the_bench_summed_week_by_week(self):
        for e in (12, 13, 14, 15):
            self.project(GAMEWEEK + 1, e, 4.0)
        values = chips.bench_boost_values(self.by_week(), self.held())
        self.assertEqual([(v.gameweek, v.value) for v in values],
                         [(3, 4.0), (4, 16.0), (5, 4.0)])
        self.assertEqual(values[0].note, "P12, P13, P14, P15")

    def test_triple_captain_is_the_best_xi_player_with_his_fixtures(self):
        self.project(GAMEWEEK + 1, 7, 9.6, fixtures=2)
        self.project(GAMEWEEK + 1, 14, 20.0)        # bench: never the captain
        values = chips.triple_captain_values(self.by_week(), self.held())
        week = next(v for v in values if v.gameweek == GAMEWEEK + 1)
        self.assertEqual((week.value, week.note), (9.6, "P7, 2 fixtures"))

    def held(self):
        return held.read(self.conn, warehouse.latest(self.conn))

    def test_the_post_move_squad_puts_the_incoming_player_in_the_outgoing_slot(self):
        before = self.held()
        move = {"out": {"element_id": 1},
                "in": {"element_id": 17, "name": "P17", "team_id": 17, "now_cost": 60}}
        after = before.with_move(move)
        first = after.players[0]
        self.assertEqual((first.element_id, first.position, first.team_id), (17, 1, 17))
        self.assertEqual(first.element_type, before.players[0].element_type)
        # Bought at today's price, paid from the bank: the budget a rebuild has is the same.
        self.assertEqual(after.bank, before.bank + 50 - 60)
        self.assertEqual(after.budget, before.budget)
        self.assertEqual(before.with_move(None), before)
        stranger = dict(move, out={"element_id": 99})
        self.assertEqual(before.with_move(stranger), before)

    def test_evaluate_reports_every_chip_in_fpls_order(self):
        self.warehouse.state(chips=json.dumps(FIRST_SET))
        self.conn.commit()
        verdicts = chips.evaluate(self.conn, GAMEWEEK, MODEL_VERSION, self.held())
        self.assertEqual([v.state.name for v in verdicts],
                         ["bboost", "3xc", "wildcard", "freehit"])
        self.assertTrue(verdicts[0].evaluated)
        self.assertEqual(verdicts[2].reason, "played in GW3")
        self.assertIn("not FPL-shaped", verdicts[3].reason)      # 4 GKP in this fixture
        line = chips.chips_line(verdicts, GAMEWEEK)
        self.assertIn("bench boost hold (+4.0, bar 15)", line)
        self.assertIn("wildcard played in GW3 · free hit not evaluated", line)
        self.assertIn("set expires after GW19 (17 weeks left)", line)

    def test_no_chips_captured_is_said_not_guessed(self):
        self.assertEqual(chips.evaluate(self.conn, GAMEWEEK, MODEL_VERSION, self.held()),
                         [])
        self.assertIn("no chips captured", chips.chips_line([], GAMEWEEK))


# --------------------------------------------------------------------------
# Through the brief: the trigger, the line, the section, the record
# --------------------------------------------------------------------------

from pathlib import Path
import tempfile

from fpl_agent.engine import brief, recommend
from test_brief import NOW


class ChipVerdictTests(unittest.TestCase):

    def setUp(self):
        self.conn = storage.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.warehouse = Warehouse(self.conn).healthy()
        self.warehouse.state(chips=json.dumps(FIRST_SET))
        self.conn.commit()

    def bench(self, xp, gameweek=GAMEWEEK):
        for e in (12, 13, 14, 15):
            self.conn.execute(
                "UPDATE projection SET expected_points = ? WHERE element_id = ? "
                "AND gameweek = ?", (xp, e, gameweek))
        self.conn.commit()

    def evaluate(self):
        # No move can clear this bar: these tests are about the chips on the squad as held.
        return brief.evaluate(self.conn, GAMEWEEK, now=NOW, include_token=False,
                              min_net_xp=1e9, learnings_dir=Path(self.tmp.name))

    def render(self, evaluation=None):
        return brief.render_brief(evaluation or self.evaluate())

    def test_a_bench_over_the_bar_is_play_now_with_its_runner_up_week(self):
        self.bench(4.5)                         # 18 > 15, and the best of the horizon
        bench = next(v for v in self.evaluate().chips if v.state.name == "bboost")
        self.assertTrue(bench.play_now)
        self.assertEqual(bench.now.note, "P12, P13, P14, P15")
        self.assertEqual(bench.now.value, 18.0)
        self.assertIn("clears the 15 bar", bench.reason)

    def test_a_bench_under_the_bar_holds_and_says_the_numbers(self):
        bench = next(v for v in self.evaluate().chips if v.state.name == "bboost")
        self.assertFalse(bench.play_now)
        self.assertIn("hold: +4.0 now", bench.reason)
        self.assertIn("under the 15 bar", bench.reason)

    def test_the_block_and_the_section_carry_the_verdicts(self):
        self.bench(4.5)
        text = self.render()
        self.assertIn("- **Chips:** bench boost PLAY NOW (+18.0, bar 15) "
                      "(best projected: GW3 (deadline 5 Sep 09:30), provisional)", text)
        self.assertIn("triple captain hold (+1.0, bar 9) "
                      "(best projected: GW3 (deadline 5 Sep 09:30), provisional)", text)
        self.assertIn("wildcard played in GW3 (deadline 5 Sep 09:30)", text)
        self.assertIn("free hit not evaluated", text)
        self.assertIn("## Chips", text)
        self.assertIn("| GW3 (deadline 5 Sep 09:30) * | +18.0 (P12, P13, P14, P15) | +1.0 (P1) |", text)
        self.assertIn("| GW4 (deadline unknown) | +4.0 | +1.0 |", text)
        self.assertIn("The set expires after GW19 (deadline unknown); weeks "
                      "GW6 (deadline unknown)-GW19 (deadline unknown) are not projected yet "
                      "(`project --chips`)", text)
        self.assertIn("Only the next gameweek has predicted lineups", text)

    def test_recording_a_chip_writes_a_chip_decision_with_the_values(self):
        self.bench(4.5)
        evaluation = self.evaluate()
        verdict = next(v for v in evaluation.chips if v.state.name == "bboost")
        recommend.record_chip(self.conn, verdict)
        row = self.conn.execute("SELECT * FROM decision").fetchone()
        self.assertEqual(row["kind"], "chip")
        self.assertEqual(row["gameweek"], GAMEWEEK)
        self.assertEqual(row["status"], "made")
        self.assertIn("bench boost played in gameweek 3: play now: +18.0", row["rationale"])
        payload = json.loads(row["payload"])
        self.assertEqual(payload["chip"], "bboost")
        self.assertEqual(payload["values"][0], {"gameweek": 3, "value": 18.0,
                                                "note": "P12, P13, P14, P15"})


class BaselineRebuildTests(unittest.TestCase):
    """Free hit and wildcard: the best legal fifteen against the held one."""

    #: An FPL-shaped squad from the test market (types cycle 1-4 by id).
    SHAPED = [1, 5, 2, 6, 10, 14, 18, 3, 7, 11, 15, 19, 4, 8, 12]

    def setUp(self):
        self.conn = storage.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        from unittest.mock import patch
        from fpl_agent.engine import instructions
        baseline = patch.object(instructions, "build", instructions.build_baseline)
        baseline.start()
        self.addCleanup(baseline.stop)
        self.warehouse = Warehouse(self.conn).healthy()
        self.conn.execute("DELETE FROM my_squad")
        self.warehouse.squad(self.SHAPED)
        wall = [dict(c, stop_event=GAMEWEEK + 2) for c in FIRST_SET]
        for c in wall:
            c["status_for_entry"] = "available"
            c["played_by_entry"] = []
        self.warehouse.state(chips=json.dumps(wall))
        self.conn.commit()

    def project(self, gameweek, element_id, xp):
        self.conn.execute(
            "UPDATE projection SET expected_points = ? WHERE element_id = ? "
            "AND gameweek = ? AND snapshot_id = ?",
            (xp, element_id, gameweek, self.warehouse.snapshot_id))
        self.conn.commit()

    def evaluate(self, min_net_xp=1e9):
        # By default no move can clear the bar, so the chips are valued on the squad as held.
        return brief.evaluate(self.conn, GAMEWEEK, now=NOW, include_token=False,
                              min_net_xp=min_net_xp)

    def verdict(self, name):
        return next(v for v in self.evaluate().chips if v.state.name == name)

    def test_a_flat_market_is_worth_little_and_under_the_bar(self):
        fh = self.verdict("freehit")
        self.assertTrue(fh.evaluated)
        self.assertFalse(fh.play_now)
        self.assertIn("under the 8 bar", fh.reason)
        self.assertEqual([v.gameweek for v in fh.values], [3, 4, 5])

    def test_a_week_where_the_market_leaves_the_squad_behind_fires_the_free_hit(self):
        # Three unowned midfielders worth 8 each in GW4 only: a free hit buys them.
        for e in (23, 27, 31):
            self.project(GAMEWEEK + 1, e, 8.0)
        fh = self.verdict("freehit")
        self.assertFalse(fh.play_now)
        self.assertIn("hold for GW4", fh.reason)
        week = next(v for v in fh.values if v.gameweek == GAMEWEEK + 1)
        self.assertGreater(week.value, 8.0)
        self.assertTrue(any(player.startswith("P27 ") for player in week.squad))
        self.assertEqual(len(week.squad), 15)

    def test_values_are_summed_over_the_post_move_squad(self):
        # The plan buys P23 (8.0 this week, a midfielder), so the triple captain is valued
        # on a squad that holds him: he is the captain pick, though he is not held today.
        self.project(GAMEWEEK, 23, 8.0)
        held_ids = {p.element_id for p in held.read(
            self.conn, warehouse.latest(self.conn)).players}
        self.assertNotIn(23, held_ids)
        as_held = next(v for v in self.evaluate().chips if v.state.name == "3xc")
        after = next(v for v in self.evaluate(min_net_xp=2.0).chips
                     if v.state.name == "3xc")
        self.assertNotEqual(as_held.now.note, "P23")
        self.assertEqual(after.now.note, "P23")

    def test_a_free_hit_that_clears_the_bar_this_week_fires_and_shows_the_squad(self):
        for e in (23, 27, 31):
            self.project(GAMEWEEK, e, 8.0)
        self.warehouse.state(chips=json.dumps(FIRST_SET))
        evaluation = self.evaluate()
        fh = next(v for v in evaluation.chips if v.state.name == "freehit")
        self.assertTrue(fh.play_now)
        text = brief.render_brief(evaluation)
        self.assertIn("The free hit squad for GW3 (deadline 5 Sep 09:30) "
                      "(XI first, then bench): ", text)
        self.assertIn("P23 £5.0m 8.0; P27 £5.0m 8.0; P31 £5.0m 8.0", text)

    def test_the_wildcard_is_valued_over_its_horizon_capped_at_the_wall(self):
        # The wall is GW5, so a GW3 wildcard spans 3-5 and a GW5 one just 5.
        for e in (23, 27, 31):
            for gw in (GAMEWEEK, GAMEWEEK + 1, GAMEWEEK + 2):
                self.project(gw, e, 8.0)
        wc = self.verdict("wildcard")
        self.assertTrue(wc.play_now)
        self.assertIn("over normal moves", wc.reason)
        by_week = {v.gameweek: v.value for v in wc.values}
        self.assertGreater(by_week[3], by_week[5])       # three weeks of gain vs one
        text = brief.render_brief(brief.evaluate(
            self.conn, GAMEWEEK, now=NOW, include_token=False, min_net_xp=1e9,
            learnings_dir=Path(self.tmp.name)))
        self.assertIn("moot if you play the wildcard (see Chips)", text)

    def test_the_budget_is_bank_plus_selling_prices(self):
        self.assertEqual(held.read(self.conn, warehouse.latest(self.conn)).budget,
                         10 + 15 * 50)

    def one_club_worth_buying(self, club=5):
        """P23, P27 and P31 moved into a club the squad already holds two of (P1, P5),
        and made the best buys in every week."""
        self.conn.execute(
            "UPDATE player SET team_id = ? WHERE element_id IN (1, 23, 27, 31)", (club,))
        for e in (23, 27, 31):
            for gw in (GAMEWEEK, GAMEWEEK + 1, GAMEWEEK + 2):
                self.project(gw, e, 8.0)
        return {r["element_id"] for r in self.conn.execute(
            "SELECT element_id FROM player WHERE team_id = ?", (club,))}

    def most_from_one_club(self, verdict, club_ids):
        return max(sum(1 for line in v.squad if int(line.split()[0][1:]) in club_ids)
                   for v in verdict.values)

    def most_after_a_move(self):
        holding = held.read(self.conn, warehouse.latest(self.conn))
        return max(max(holding.with_move(m).club_counts().values())
                   for m in recommend.recommend(self.conn, limit=50))

    def test_a_club_is_filled_to_the_limit_when_it_is_worth_it(self):
        club = self.one_club_worth_buying()
        self.assertEqual(self.most_from_one_club(self.verdict("freehit"), club), 3)
        self.assertEqual(self.most_after_a_move(), 3)

    def test_rebuilds_and_transfers_honour_game_configs_club_limit(self):
        """FPL publishes the club limit; at 2, neither rebuild holds a third from one
        club and the transfer ranking does not propose one either."""
        club = self.one_club_worth_buying()
        self.conn.execute("""UPDATE game_config SET rules = '{"squad_team_limit": 2}'""")
        self.conn.commit()
        evaluation = self.evaluate()
        for name in ("freehit", "wildcard"):
            verdict = next(v for v in evaluation.chips if v.state.name == name)
            self.assertTrue(verdict.values, name)
            self.assertLessEqual(self.most_from_one_club(verdict, club), 2, name)
        self.assertEqual(self.most_after_a_move(), 2)
