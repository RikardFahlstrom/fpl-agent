"""Only previously settled observations may change a new forecast."""

import json
import unittest

from fpl_agent.engine import calibration, projection
from test_projection import SeedMixin


class CalibrationTests(SeedMixin, unittest.TestCase):
    def setUp(self):
        self.conn = self._seed()
        self.addCleanup(self.conn.close)
        self.conn.execute("UPDATE snapshot SET gameweek = 5")
        self.conn.execute("UPDATE fixture SET event = 5")

    def grade_round(self, week, actual, version="0.6.0", adjustment=0):
        for player in range(1, 41):
            self.conn.execute(
                "INSERT OR IGNORE INTO player VALUES (?, 'P', 'A', 'B', 1, 4, 't', 't')",
                (player,))
            row = self.conn.execute(
                """INSERT INTO projection
                   (snapshot_id, gameweek, element_id, model_version, expected_points,
                    components, created_at) VALUES (1, ?, ?, ?, ?, ?, 't')""",
                (week, player, version, 2 + adjustment, json.dumps({"calibration": adjustment})))
            self.conn.execute(
                "INSERT INTO outcome VALUES (?,?,?,?,?,?,?,1,50,4,'t')",
                (row.lastrowid, player, week, version, 2 + adjustment, actual, 2 + adjustment - actual))

    def adjustments(self):
        return calibration.position_adjustments(self.conn, 5, projection.MODEL_VERSION)

    def test_requires_history_and_excludes_the_target_and_incompatible_versions(self):
        self.grade_round(1, 4)
        self.grade_round(2, 4)
        self.grade_round(3, 4, "0.5.0")
        self.grade_round(5, 4)
        self.assertEqual(self.adjustments(), {})

    def test_correction_is_bounded_and_repeated_projection_does_not_compound(self):
        projection.project_gameweek(self.conn)
        def points():
            return self.conn.execute(
                "SELECT expected_points FROM projection WHERE gameweek = 5").fetchone()[0]
        original = points()
        self.assertGreater(original, 0)
        for week in (1, 2, 3, 4):
            self.grade_round(week, 0)
        self.assertEqual(self.adjustments(), {4: -0.05})
        for _ in range(2):
            projection.project_gameweek(self.conn)
            self.assertAlmostEqual(points(), original * 0.95, delta=0.001)

    def test_rejects_an_adjustment_that_hurt_the_next_round(self):
        for week in (1, 2, 3):
            self.grade_round(week, 6)
        self.grade_round(4, 0)
        self.assertEqual(self.adjustments(), {})

    def test_one_observation_per_player_and_round_uses_uncorrected_baseline(self):
        for week in (1, 2, 3, 4):
            self.grade_round(week, 6)
            self.grade_round(week, 2.2, projection.MODEL_VERSION, adjustment=0.1)
        self.assertAlmostEqual(self.adjustments()[4], 32 / 1320)

    def test_a_reprojection_after_the_deadline_cannot_train_the_model(self):
        for week in range(1, 5):
            self.grade_round(week, 0)
        self.conn.execute("UPDATE snapshot SET deadline_time = '2026-09-10T12:00:00Z'")
        self.conn.execute("UPDATE projection SET created_at = '2026-09-10T11:00:00+00:00'")
        self.assertEqual(self.adjustments(), {4: -0.05})
        self.conn.execute("UPDATE projection SET created_at = '2026-09-10T12:01:00+00:00' "
                          "WHERE gameweek = 4")
        self.assertEqual(self.adjustments(), {})
