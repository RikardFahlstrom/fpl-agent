"""Estimate positional bias and check it against subsequent rounds before applying it."""

import sqlite3
from collections import defaultdict
from dataclasses import dataclass

MIN_ROUNDS = 3
MIN_OBSERVATIONS = 100
PRIOR_POINTS = 1000
MAX_CHANGE = 0.05


@dataclass
class PositionHistory:
    rounds: int = 0
    observations: int = 0
    predicted: float = 0.0
    residual: float = 0.0
    squared_error_saved: float = 0.0

    def correction(self) -> float:
        """Shrink small samples toward zero with 1,000 correctly forecast prior points."""
        if self.rounds < MIN_ROUNDS or self.observations < MIN_OBSERVATIONS:
            return 0.0
        change = self.residual / (self.predicted + PRIOR_POINTS)
        return max(-MAX_CHANGE, min(MAX_CHANGE, change))

    def observe_round(self, forecasts: list[tuple[float, float]]) -> None:
        # Evaluate the correction available *before* this round, then learn from it.
        change = self.correction()
        for predicted, actual in forecasts:
            error = actual - predicted
            self.squared_error_saved += error ** 2 - (error - predicted * change) ** 2
            self.predicted += predicted
            self.residual += error
        self.rounds += 1
        self.observations += len(forecasts)


def position_adjustments(conn: sqlite3.Connection, before_gameweek: int,
                         model_version: str) -> dict[int, float]:
    """Replay settled forecasts in order, once per player and round.

    Version 0.6.0 is the unadjusted baseline. Remove each saved correction so
    rerunning the job never compounds a previous adjustment. Squared error
    rewards accurate expected points, including occasional high scores.
    """
    rows = conn.execute(
        """WITH forecasts AS (
               SELECT o.element_type, o.gameweek, o.actual_points,
                      o.expected_points - COALESCE(json_extract(p.components,
                          '$.calibration'), 0) AS raw_points,
                      ROW_NUMBER() OVER (PARTITION BY o.gameweek, o.element_id
                                         ORDER BY p.snapshot_id DESC, p.id DESC) AS priority
               FROM outcome o JOIN projection p ON p.id = o.projection_id
               JOIN snapshot s ON s.id = p.snapshot_id
               WHERE (s.deadline_time IS NULL OR julianday(p.created_at) < julianday(s.deadline_time))
                 AND o.gameweek < ? AND o.model_version IN ('0.6.0', ?)
                 AND o.element_type BETWEEN 1 AND 4
           )
           SELECT gameweek, element_type, raw_points, actual_points
           FROM forecasts WHERE priority = 1 AND raw_points > 0
           ORDER BY gameweek, element_type""", (before_gameweek, model_version))
    rounds = defaultdict(list)
    for week, position, predicted, actual in rows:
        rounds[week, position].append((predicted, actual))
    history = defaultdict(PositionHistory)
    for (_, position), forecasts in rounds.items():
        history[position].observe_round(forecasts)
    return {position: sample.correction() for position, sample in history.items()
            if sample.squared_error_saved > 0 and sample.correction()}
