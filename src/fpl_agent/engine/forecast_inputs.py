"""Estimate selection, playing time and fixture strengths from pre-deadline data."""

import sqlite3
from collections import defaultdict

from .scoring import SAVES_PER


def playing_time(conn: sqlite3.Connection) -> dict[int, dict[str, float]]:
    """Weight recent starts separately from season starts and shrink small samples."""
    history = defaultdict(list)
    for player, starts, minutes, saves in conn.execute(
        """SELECT element_id, starts, minutes, json_extract(raw, '$.saves')
           FROM player_gameweek ORDER BY round DESC"""
    ):
        history[player].append((starts or 0, minutes or 0, saves or 0))
    estimates = {}
    for player, games in history.items():
        starts = [minutes for started, minutes, _ in games if started]
        subs = [minutes for started, minutes, _ in games if not started and minutes]
        recent = games[:5]
        estimates[player] = {
            "recent": sum(start for start, _, _ in recent) / len(recent),
            "start_minutes": (sum(starts) + 3 * 82) / (len(starts) + 3),
            "sub_minutes": (sum(subs) + 3 * 18) / (len(subs) + 3),
            "cameo": (len(subs) + 1.4) / (len(games) - len(starts) + 4),
            "long": (sum(m >= 60 for m in starts) + 3.6) / (len(starts) + 4),
            "saves": sum(saves // SAVES_PER for _, _, saves in games)
            / (len(starts) + len(subs) + 2),
        }
    return estimates


def attack_strength(conn: sqlite3.Connection, snapshot_id: int) -> dict[int, float]:
    """Estimate team xG per match. Player minutes sum to about 990 per team match."""
    rows = conn.execute(
        """SELECT p.team_id, sum(ps.expected_goals_per_90 * ps.minutes), sum(ps.minutes)
           FROM player_snapshot ps JOIN player p USING(element_id)
           WHERE snapshot_id = ? AND ps.minutes > 0 GROUP BY p.team_id""",
        (snapshot_id,),
    )
    return {
        club: (weighted / 90 + 5 * 1.4) / (minutes / 990 + 5)
        for club, weighted, minutes in rows
        if weighted is not None
    }


def fixture_factors(fixtures, attack, conceded):
    """Blend FPL difficulty with opponent xG, xGC and a modest home advantage."""
    for matches in fixtures.values():
        for match in matches:
            opponent = match["opponent"]
            venue = 1.06 if match["home"] else 0.94
            difficulty = (match["difficulty"] - 3) * 0.12
            vulnerability = conceded.get(opponent, 1.4) / 1.4
            threat = attack.get(opponent, 1.4) / 1.4
            match["attack"] = venue * (1 - difficulty + 0.35 * (vulnerability - 1))
            match["concede"] = (1 + difficulty + 0.35 * (threat - 1)) / venue
