"""Settling and calibration. Offline: actuals and projections are constructed locally."""
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from fpl_agent.engine import settle, storage, warehouse
from fpl_agent.engine.projection import MODEL_VERSION
from fpl_agent.engine.settle import ActualsMissing, GameweekNotFinished
from fpl_agent.engine.actuals import BackfillResult


def _seed_outcomes(conn, rows):
    """Seed outcome rows together with the projections they reference."""
    conn.execute("INSERT INTO snapshot (captured_at, gameweek, kind) VALUES ('t',2,'test')")
    snapshot_id = conn.execute("SELECT MAX(id) AS id FROM snapshot").fetchone()["id"]
    for i, (expected, actual, p_start, cost, element_type) in enumerate(rows, 1):
        conn.execute("INSERT OR REPLACE INTO player VALUES (?,?,'F','S',1,?,'t','t')",
                     (i, f"P{i}", element_type))
        conn.execute(
            """INSERT INTO projection (id, snapshot_id, gameweek, element_id,
               model_version, expected_points, p_start, expected_minutes, fixture_count,
               components, created_at) VALUES (?,?,2,?, ?, ?, ?, 80, 1, '{}', 't')""",
            (i, snapshot_id, i, MODEL_VERSION, expected, p_start))
    conn.executemany(
        "INSERT OR REPLACE INTO outcome VALUES (?,?,2,?,?,?,?,?,?,?,'t')",
        [(i, i, MODEL_VERSION, expected, actual, expected - actual, p_start, cost, element_type)
         for i, (expected, actual, p_start, cost, element_type) in enumerate(rows, 1)])
    conn.commit()


class SettleTests(unittest.TestCase):
    def setUp(self):
        self.conn = storage.connect(":memory:")
        self.addCleanup(self.conn.close)

    def _snapshot(self, gameweek=2, snapshot_id=None):
        self.conn.execute(
            "INSERT INTO snapshot (captured_at, gameweek, kind) VALUES ('t', ?, 'test')",
            (gameweek,))
        return self.conn.execute("SELECT MAX(id) AS id FROM snapshot").fetchone()["id"]

    def _player(self, element_id, element_type=3, now_cost=55):
        self.conn.execute(
            "INSERT OR REPLACE INTO player VALUES (?,?,?,?,?,?,'t','t')",
            (element_id, f"P{element_id}", "F", "S", 1, element_type))

    def _projection(self, snapshot_id, element_id, gameweek, expected, p_start=1.0,
                    now_cost=55, model_version=MODEL_VERSION):
        self.conn.execute(
            """INSERT OR REPLACE INTO player_snapshot (snapshot_id, element_id, now_cost,
               minutes, status, raw) VALUES (?,?,?,900,'a','{}')""",
            (snapshot_id, element_id, now_cost))
        self.conn.execute(
            """INSERT INTO projection (snapshot_id, gameweek, element_id, model_version,
               expected_points, p_start, expected_minutes, fixture_count, components,
               created_at) VALUES (?,?,?,?,?,?,80,1,'{}','t')""",
            (snapshot_id, gameweek, element_id, model_version, expected, p_start))

    def _actual(self, element_id, gameweek, points):
        self.conn.execute(
            "INSERT OR REPLACE INTO player_gameweek (element_id, round, total_points, "
            "minutes, raw) VALUES (?,?,?,90,'{}')", (element_id, gameweek, points))

    def test_double_gameweek_keeps_both_fixtures_and_grades_one_combined_score(self):
        from fpl_agent.engine import grading
        snapshot = self._snapshot()
        self._fixtures(2)
        self._round_was_fetched(2)
        self._player(900)
        self._projection(snapshot, 900, 2, 7)
        history = [dict(element=900, round=2, fixture=f, minutes=m, total_points=pts)
                   for f, m, pts in [(201, 60, 3), (202, 90, 8)]]
        for _ in range(2):
            storage.record_player_gameweeks(self.conn, history)
        self.assertEqual(grading.actuals(self.conn, 2, [900])[900], grading.Actual(11, 150))
        self.assertEqual(settle.settle_gameweek(self.conn, 2), 1)
        self.assertEqual(self.conn.execute("SELECT actual_points FROM outcome").fetchone()[0], 11)

    def _fixtures(self, gameweek, finished=True):
        self.conn.execute(
            "INSERT OR REPLACE INTO fixture VALUES (?,?,1,2,3,3,NULL,NULL,NULL,?,'{}')",
            (gameweek * 100, gameweek, 1 if finished else 0))
        self.conn.commit()

    def _round_was_fetched(self, gameweek, players=22):
        """Seed the actuals a played round carries, for tests that expect grading.

        Eleven a side per finished fixture is the floor the ledger demands, so a test
        that grades a round has to look like a round whose backfill actually ran. These
        players hold no projections, so they never change what is graded.
        """
        for element_id in range(900, 900 + players):
            self._player(element_id)
            self._actual(element_id, gameweek, 2)
        self.conn.commit()

    def test_refuses_a_gameweek_that_has_not_finished(self):
        """Regression: grading an unplayed gameweek scored everyone against a zero that
        had not happened, reading as a huge over-projection."""
        snapshot_id = self._snapshot(gameweek=3)
        self._player(1)
        self._projection(snapshot_id, 1, 3, expected=5.0)
        self._fixtures(3, finished=False)

        with self.assertRaises(GameweekNotFinished):
            settle.settle_gameweek(self.conn, 3)
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM outcome").fetchone()[0], 0)

    def _settleable_fixture(self, gameweek, finished=True):
        """A gameweek that is finished and has a projection from a snapshot targeting it."""
        snapshot_id = self._snapshot(gameweek=gameweek)
        self._player(gameweek)
        self._projection(snapshot_id, gameweek, gameweek, expected=5.0)
        self._fixtures(gameweek, finished=finished)
        return snapshot_id

    def test_a_round_still_being_played_is_not_offered(self):
        """The bug that would have cost the season's first calibration.

        `deploy/fpl-cron.sh` asked for the highest gameweek with *any* finished fixture,
        so on the Saturday of gameweek 4 it offered a round still in progress, `settle`
        refused it, and an ungraded gameweek 3 was stepped over - the next morning it
        picked 4 again, and 3 would never have been graded at all.
        """
        self._settleable_fixture(3, finished=True)
        self._settleable_fixture(4, finished=True)
        # One gameweek-4 fixture still to kick off.
        self.conn.execute(
            "INSERT OR REPLACE INTO fixture VALUES (401,4,3,4,3,3,NULL,NULL,NULL,0,'{}')")
        self.conn.commit()

        self.assertEqual(settle.settleable_gameweeks(self.conn), [3])

    def test_every_pending_gameweek_is_offered_oldest_first(self):
        """A week the box was down must catch up, not be skipped."""
        self._settleable_fixture(3)
        self._settleable_fixture(4)
        self.assertEqual(settle.settleable_gameweeks(self.conn), [3, 4])

    def test_a_gameweek_without_a_projection_targeting_it_is_never_offered(self):
        """Rounds played before the warehouse existed can never be graded, so offering
        them would mail a refusal every morning for the rest of the season."""
        self._fixtures(1, finished=True)
        snapshot_id = self._snapshot(gameweek=3)
        self._player(1)
        # Projected *for* gameweek 1 but from a snapshot targeting 3: made after the fact.
        self._projection(snapshot_id, 1, 1, expected=5.0)

        self.assertEqual(settle.settleable_gameweeks(self.conn), [])

    def test_a_graded_gameweek_is_not_offered_again(self):
        self._settleable_fixture(3)
        self.assertEqual(settle.settleable_gameweeks(self.conn), [3])
        projection_id = self.conn.execute(
            "SELECT id FROM projection WHERE gameweek = 3").fetchone()["id"]
        self.conn.execute(
            "INSERT INTO outcome VALUES (?,3,3,?,5.0,4.0,1.0,1.0,55,3,'t')",
            (projection_id, MODEL_VERSION))
        self.conn.commit()

        self.assertEqual(settle.settleable_gameweeks(self.conn), [])

    def test_the_list_flag_prints_them_one_per_line(self):
        """What `deploy/fpl-cron.sh` consumes, so `for gw in $(...)` must be safe."""
        self._settleable_fixture(3)
        self._settleable_fixture(4)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fpl.db"
            disk = storage.connect(path)
            self.conn.backup(disk)
            disk.close()
            out = StringIO()
            # `main` loads the real `fpl-agent.ini` into the environment, which
            # outlives the test; restore whatever it set.
            with redirect_stdout(out), mock.patch.dict(os.environ):
                code = settle.main(["--db", str(path), "--list"])
        self.assertEqual(code, 0)
        self.assertEqual(out.getvalue().split(), ["3", "4"])

    def test_the_list_flag_refuses_a_warehouse_that_is_not_there(self):
        """Never "nothing to settle" for a database that does not exist, and never
        create one to find out."""
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "nope.db"
            with mock.patch.dict(os.environ):
                code = settle.main(["--db", str(missing), "--list"])
            self.assertNotEqual(code, 0)
            self.assertFalse(missing.exists(), "--list created the warehouse")

    def test_grades_against_actuals(self):
        snapshot_id = self._snapshot(gameweek=2)
        self._fixtures(2)
        self._round_was_fetched(2)
        for element_id, expected, actual in [(1, 5.0, 8.0), (2, 3.0, 1.0)]:
            self._player(element_id)
            self._projection(snapshot_id, element_id, 2, expected)
            self._actual(element_id, 2, actual)
        self.conn.commit()

        self.assertEqual(settle.settle_gameweek(self.conn, 2), 2)
        rows = {r["element_id"]: r for r in
                self.conn.execute("SELECT * FROM outcome ORDER BY element_id")}
        self.assertEqual(rows[1]["actual_points"], 8.0)
        self.assertAlmostEqual(rows[1]["error"], -3.0)   # under-projected
        self.assertAlmostEqual(rows[2]["error"], +2.0)   # over-projected

    def test_a_player_who_never_featured_scores_zero(self):
        """No player_gameweek row means he did not make a squad, which is a real miss."""
        snapshot_id = self._snapshot(gameweek=2)
        self._fixtures(2)
        self._round_was_fetched(2)
        self._player(1)
        self._projection(snapshot_id, 1, 2, expected=6.0)
        self.conn.commit()

        settle.settle_gameweek(self.conn, 2)
        row = self.conn.execute("SELECT * FROM outcome").fetchone()
        self.assertEqual(row["actual_points"], 0.0)
        self.assertAlmostEqual(row["error"], 6.0)

    def test_only_the_projection_current_at_the_deadline_is_graded(self):
        """A horizon projection made two gameweeks earlier is not the decision-time one."""
        early = self._snapshot(gameweek=1)          # targeted gw1, also projected gw2
        self._player(1)
        self._projection(early, 1, 2, expected=9.9)
        late = self._snapshot(gameweek=2)           # the snapshot that targeted gw2
        self._projection(late, 1, 2, expected=4.0)
        self._snapshot(gameweek=2)                  # last night's capture, never projected
        self._actual(1, 2, 4.0)
        self._fixtures(2)
        self._round_was_fetched(2)
        self.conn.commit()

        self.assertEqual(settle.settle_gameweek(self.conn, 2), 1)
        row = self.conn.execute("SELECT * FROM outcome").fetchone()
        self.assertEqual(row["expected_points"], 4.0)

    def test_a_later_snapshot_that_did_project_wins(self):
        """Re-running the deadline projects again, and that is the decision-time one."""
        first = self._snapshot(gameweek=2)
        self._player(1)
        self._projection(first, 1, 2, expected=9.9)
        second = self._snapshot(gameweek=2)
        self._projection(second, 1, 2, expected=4.0)
        self._actual(1, 2, 4.0)
        self._fixtures(2)
        self._round_was_fetched(2)
        self.conn.commit()

        self.assertEqual(settle.settle_gameweek(self.conn, 2), 1)
        row = self.conn.execute("SELECT * FROM outcome").fetchone()
        self.assertEqual(row["expected_points"], 4.0)

    def test_refuses_a_finished_gameweek_whose_actuals_were_never_fetched(self):
        """Regression: a backfill that lost every element-summary left the fixtures
        finished and the rows absent, and COALESCE graded 652 players as zeroes."""
        snapshot_id = self._snapshot(gameweek=2)
        self._player(1)
        self._projection(snapshot_id, 1, 2, expected=5.0)
        self._fixtures(2, finished=True)
        self.conn.commit()

        with self.assertRaises(ActualsMissing):
            settle.settle_gameweek(self.conn, 2)
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM outcome").fetchone()[0], 0)

    def test_settling_twice_replaces_rather_than_duplicates(self):
        snapshot_id = self._snapshot(gameweek=2)
        self._fixtures(2)
        self._round_was_fetched(2)
        self._player(1)
        self._projection(snapshot_id, 1, 2, expected=5.0)
        self._actual(1, 2, 3.0)
        self.conn.commit()

        settle.settle_gameweek(self.conn, 2)
        settle.settle_gameweek(self.conn, 2)
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM outcome").fetchone()[0], 1)


class _StubClient:
    """Stands in for FPLClient: settle only ever asks it for fixtures."""

    def __init__(self, fixtures):
        self.fixtures = fixtures
        self.closed = False

    async def get_fixtures(self):
        return self.fixtures

    async def close(self):
        self.closed = True


class RunTests(unittest.IsolatedAsyncioTestCase):
    """The command as it runs unattended, where nothing is there to read the warnings."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db = Path(self._tmp.name) / "fpl.db"
        self.conn = storage.connect(self.db)
        self.addCleanup(self.conn.close)
        self.conn.execute(
            "INSERT INTO snapshot (captured_at, gameweek, kind) VALUES ('t',2,'test')")
        snapshot_id = self.conn.execute("SELECT MAX(id) AS id FROM snapshot").fetchone()["id"]
        for element_id in range(1, 24):
            self.conn.execute(
                "INSERT OR REPLACE INTO player VALUES (?,?,'F','S',1,3,'t','t')",
                (element_id, f"P{element_id}"))
            self.conn.execute(
                "INSERT OR REPLACE INTO player_gameweek (element_id, round, total_points,"
                " minutes, raw) VALUES (?,2,2,90,'{}')", (element_id,))
        self.conn.execute(
            """INSERT OR REPLACE INTO player_snapshot (snapshot_id, element_id, now_cost,
               minutes, status, raw) VALUES (?,1,55,900,'a','{}')""", (snapshot_id,))
        self.conn.execute(
            """INSERT INTO projection (snapshot_id, gameweek, element_id, model_version,
               expected_points, p_start, expected_minutes, fixture_count, components,
               created_at) VALUES (?,2,1,?,5.0,1.0,80,1,'{}','t')""",
            (snapshot_id, MODEL_VERSION))
        # The stored fixture still says the gameweek is running: only a snapshot writes
        # that flag, and no snapshot has run since it finished.
        self.conn.execute(
            "INSERT OR REPLACE INTO fixture VALUES (200,2,1,2,3,3,NULL,NULL,NULL,0,'{}')")
        self.conn.commit()

    def _args(self, **overrides):
        args = dict(db=self.db, gameweek=2, model_version=MODEL_VERSION, learn=False,
                    learnings=Path(self._tmp.name) / "learnings", no_backfill=True)
        args.update(overrides)
        return SimpleNamespace(**args)

    def _client(self):
        return _StubClient([{"id": 200, "event": 2, "team_h": 1, "team_a": 2,
                             "finished": True}])

    def _outcomes(self):
        return self.conn.execute("SELECT COUNT(*) FROM outcome").fetchone()[0]

    async def test_fixtures_are_refreshed_before_the_finished_check(self):
        """Whether the gameweek is over cannot depend on an unrelated nightly job."""
        self.assertFalse(warehouse.gameweeks(self.conn, MODEL_VERSION).get(2).finished)
        with mock.patch.object(settle, "FPLClient", return_value=self._client()):
            self.assertEqual(await settle._run(self._args()), 0)
        self.assertEqual(self._outcomes(), 1)

    async def test_a_round_with_no_actuals_exits_distinctly(self):
        """An operator reading only the status must not mistake this for an unplayed
        gameweek: the fixtures were played, the fetch was what failed."""
        self.conn.execute("DELETE FROM player_gameweek WHERE round = 2")
        self.conn.commit()
        with mock.patch.object(settle, "FPLClient", return_value=self._client()):
            code = await settle._run(self._args())
        self.assertEqual(code, 6)
        self.assertEqual(self._outcomes(), 0)

    async def test_a_backfill_that_lost_players_settles_nothing(self):
        """Those players would be graded as having scored zero, which they did not."""
        lost = BackfillResult(rows=0, attempted=652, failed=100)
        with mock.patch.object(settle, "FPLClient", return_value=self._client()), \
             mock.patch.object(settle, "backfill_actuals", return_value=lost):
            code = await settle._run(self._args(no_backfill=False))
        self.assertEqual(code, 5, "the same code snapshot returns for a lost backfill")
        self.assertEqual(self._outcomes(), 0)

    async def test_a_backfill_within_tolerance_still_settles(self):
        """One player the API refused is not a reason to throw the gameweek away."""
        fine = BackfillResult(rows=600, attempted=652, failed=1)
        with mock.patch.object(settle, "FPLClient", return_value=self._client()), \
             mock.patch.object(settle, "backfill_actuals", return_value=fine):
            self.assertEqual(await settle._run(self._args(no_backfill=False)), 0)
        self.assertEqual(self._outcomes(), 1)


class CalibrationTests(unittest.TestCase):
    def setUp(self):
        self.conn = storage.connect(":memory:")
        self.addCleanup(self.conn.close)

    def _outcomes(self, rows):
        _seed_outcomes(self.conn, rows)

    def test_bias_is_predicted_minus_actual(self):
        self._outcomes([(5.0, 3.0, 1.0, 55, 3), (4.0, 2.0, 1.0, 55, 3)])
        overall = settle.calibration(self.conn, 2)["overall"][0]
        self.assertAlmostEqual(overall.bias, 2.0)     # over-projecting
        self.assertAlmostEqual(overall.mae, 2.0)

    def test_slices_split_by_position_price_and_start_probability(self):
        self._outcomes([(5.0, 1.0, 0.9, 120, 4), (2.0, 2.0, 0.1, 45, 2)])
        slices = settle.calibration(self.conn, 2)
        self.assertEqual({s.name for s in slices["by_position"]}, {"FWD", "DEF"})
        names = {s.name for s in slices["by_price"]}
        self.assertIn("elite (£10.0m+)", names)
        self.assertIn("budget (<£5.0m)", names)
        self.assertTrue(slices["by_start_probability"])

    def test_no_outcomes_yields_nothing(self):
        self.assertEqual(settle.calibration(self.conn, 2), {})

    def test_small_slices_are_not_reported_as_findings(self):
        """Two elite players with a huge miss is not evidence about elite players."""
        self._outcomes([(5.0, 30.0, 1.0, 120, 4), (6.0, 28.0, 1.0, 130, 4)]
                       + [(2.0, 2.0, 1.0, 55, 3)] * 0)
        slices = settle.calibration(self.conn, 2)
        self.assertIsNone(settle.biggest_deviation(slices))

    def test_the_largest_well_evidenced_bias_is_chosen(self):
        big = [(4.0, 1.0, 0.9, 55, 3)] * 25      # MID, +3.0 bias, n=25
        small = [(2.0, 2.0, 0.9, 55, 2)] * 25    # DEF, no bias
        self._outcomes(big + small)
        group, worst = settle.biggest_deviation(settle.calibration(self.conn, 2))
        self.assertEqual(worst.name, "MID")
        self.assertAlmostEqual(worst.bias, 3.0)


class LearningFileTests(unittest.TestCase):
    def setUp(self):
        self.conn = storage.connect(":memory:")
        self.addCleanup(self.conn.close)
        _seed_outcomes(self.conn, [(4.0, 1.0, 0.9, 55, 3)] * 25)

    def test_writes_frontmatter_and_evidence(self):
        slices = settle.calibration(self.conn, 2)
        with tempfile.TemporaryDirectory() as tmp:
            path = settle.draft_learning(slices, 2, directory=Path(tmp))
            self.assertIsNotNone(path)
            text = path.read_text()

        self.assertTrue(text.startswith("---"))
        self.assertIn("status: proposed", text)       # drafted, never auto-applied
        self.assertIn("action: none yet", text)
        self.assertIn("gameweek: 2", text)
        self.assertIn(f"model_version: {MODEL_VERSION}", text)
        self.assertIn("over-projected", text)
        self.assertIn("| group | slice | n |", text)  # the evidence travels with it

    def test_nothing_written_when_no_slice_deviates(self):
        conn = storage.connect(":memory:")
        self.addCleanup(conn.close)
        _seed_outcomes(conn, [(2.0, 2.0, 0.9, 55, 3)] * 25)
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(settle.draft_learning(
                settle.calibration(conn, 2), 2, directory=Path(tmp)))


if __name__ == "__main__":
    unittest.main()
