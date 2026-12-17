"""Replay archived pre-deadline decisions. Never modify the source warehouse."""

import sqlite3
from datetime import datetime
from dataclasses import replace
from math import sqrt

from .. import config
from . import (
    grading,
    held,
    instructions,
    projection,
    stance,
    storage,
    strategy,
    warehouse,
)

VERSION = projection.MODEL_VERSION


def archived_inputs(source, snapshot, week):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    source.backup(conn)
    conn.execute("DELETE FROM snapshot WHERE id > ?", (snapshot,))
    conn.execute(
        "DELETE FROM projection WHERE snapshot_id = ? AND model_version = ?",
        (snapshot, VERSION),
    )
    conn.execute("DELETE FROM predicted_lineup WHERE snapshot_id > ?", (snapshot,))
    conn.execute("DELETE FROM player_gameweek WHERE round >= ?", (week,))
    conn.execute("DELETE FROM rival_squad WHERE gameweek >= ?", (week,))
    conn.execute(
        "DELETE FROM league_standing WHERE gameweek >= ? OR captured_at >= ?",
        (week, warehouse.deadline(source, week).isoformat()),
    )
    conn.execute(
        "DELETE FROM outcome WHERE gameweek >= ? OR evaluated_at >= ?",
        (week, warehouse.deadline(source, week).isoformat()),
    )
    conn.execute(
        """DELETE FROM game_config WHERE captured_at >
                 (SELECT MIN(captured_at) FROM game_config WHERE captured_at >=
                  (SELECT captured_at FROM snapshot WHERE id=?))""",
        (snapshot,),
    )
    conn.execute(
        """UPDATE player SET team_id=json_extract(ps.raw, '$.team'),
                 element_type=json_extract(ps.raw, '$.element_type'),
                 web_name=json_extract(ps.raw, '$.web_name')
                 FROM player_snapshot ps WHERE ps.snapshot_id=? AND player.element_id=ps.element_id""",
        (snapshot,),
    )
    conn.execute(
        "DELETE FROM fixture WHERE id NOT IN (SELECT fixture_id FROM fixture_snapshot WHERE snapshot_id=?)",
        (snapshot,),
    )
    conn.execute(
        """UPDATE fixture SET event=f.event, team_h_difficulty=f.team_h_difficulty,
                 team_a_difficulty=f.team_a_difficulty, finished=CASE WHEN f.event < ? THEN 1 ELSE 0 END,
                 team_h_score=NULL, team_a_score=NULL FROM fixture_snapshot f
                 WHERE f.snapshot_id=? AND fixture.id=f.fixture_id""",
        (week, snapshot),
    )
    return conn


def scoreable_weeks(source):
    return {
        g.round
        for g in warehouse.gameweeks(source, VERSION).rounds
        if g.finished and g.has_actuals
    }


def samples(source):
    finished = scoreable_weeks(source)
    latest = {}
    for snapshot, week, captured in source.execute(
        """SELECT id,gameweek,captured_at FROM snapshot JOIN my_state ON id=snapshot_id
               WHERE EXISTS(SELECT 1 FROM fixture_snapshot WHERE snapshot_id=snapshot.id)
               ORDER BY captured_at"""
    ):
        if week in finished and datetime.fromisoformat(captured) < warehouse.deadline(
            source, week
        ):
            latest[week] = snapshot
    return latest


def score(source, week, lineup, chip=None, hits=0):
    ids = [p.element_id for p in (*lineup.xi, *lineup.bench)]
    return (
        grading.lineup_points(lineup, grading.actuals(source, week, ids), chip) - hits
    )


def replay(source, week, snapshot):
    conn = archived_inputs(source, snapshot, week)
    capture = warehouse.latest(conn)
    holding = held.read(conn, capture)
    mode = stance.read(conn, holding)
    projection.project_horizon(conn, week, strategy.HORIZON)
    projection.project_chip_window(conn, week)
    market = strategy.read_market(conn, holding, week, VERSION, mode)
    future = strategy.future_values(conn, market, VERSION)
    _, calendar = next(iter(strategy.compare(market, future, best_only=True).values()))
    first = calendar[0]
    advice = instructions.from_calendar(conn, market, VERSION, mode, calendar, ())
    baseline, _ = instructions.lineup(conn, week, VERSION, holding, mode)
    saved = None
    latest_time = None
    for (version,) in source.execute(
        "SELECT DISTINCT model_version FROM instructions WHERE gameweek=?", (week,)
    ):
        record = instructions.last_before_deadline(source, week, version)
        if (
            record
            and record.instructions.lineup
            and (latest_time is None or record.created_at > latest_time)
        ):
            latest_time = record.created_at
            old = record.instructions
            saved = score(
                source,
                week,
                old.lineup,
                old.chip,
                old.plan.chosen.hit_cost if old.plan else 0,
            )
    pairs = list(
        conn.execute(
            """SELECT a.element_id,a.expected_points,b.expected_points
            FROM projection a JOIN projection b USING(snapshot_id,gameweek,element_id)
            WHERE a.snapshot_id=? AND a.gameweek=? AND b.model_version=? AND a.id=(
                SELECT MAX(id) FROM projection p WHERE p.snapshot_id=a.snapshot_id
                AND p.gameweek=a.gameweek AND p.element_id=a.element_id AND p.model_version<>?
                AND julianday(p.created_at) < julianday(?))""",
            (
                snapshot,
                week,
                VERSION,
                VERSION,
                warehouse.deadline(source, week).isoformat(),
            ),
        )
    )
    actual = grading.actuals(source, week, [p[0] for p in pairs])
    errors = [
        (before - actual[i].points, after - actual[i].points)
        for i, before, after in pairs
    ]
    totals = [None, None]
    if len(market.weeks) == strategy.HORIZON and set(market.weeks) <= scoreable_weeks(
        source
    ):
        totals = [0, 0]
        for row in calendar:
            w = row["week"]
            unchanged, _ = instructions.lineup(conn, w, VERSION, holding, mode)
            totals[0] += score(source, w, unchanged)

            def slot(i):
                player = market.players[i]
                return instructions.Slot(
                    i, player.name, player.element_type, market.points[w][i]
                )

            planned = replace(
                baseline,
                xi=tuple(map(slot, row["xi"])),
                bench=tuple(map(slot, row["bench"])),
                captain=slot(row["captain"]),
                vice=slot(row["vice"]),
            )
            totals[1] += score(source, w, planned, row["chip"], row["hits"])
    conn.close()
    return (
        week,
        snapshot,
        mode.mode if mode.applied else "-",
        *totals,
        len(first["incoming"]),
        first["hits"],
        first["chip"] or "-",
        score(source, week, baseline),
        saved,
        score(source, week, advice.lineup, advice.chip, first["hits"]),
    ), errors


def main():
    config.load()
    source = storage.connect_readonly(storage.DEFAULT_DB_PATH)
    errors, results = [], []
    print(
        "| GW | Capture | Stance | Hold 4 | Plan 4 | Transfers | Hit | Chip | Hold | Archived | New |"
    )
    print("|---:|---:|---|---:|---:|---:|---:|---|---:|---:|---:|")
    for week, snapshot in samples(source).items():
        row, comparisons = replay(source, week, snapshot)
        results.append(row)
        errors.extend(comparisons)
        print(
            "|",
            " | ".join(str(x) if x is not None else "-" for x in row),
            "|",
            flush=True,
        )
    source.close()
    paired = [r for r in results if r[-2] is not None]
    print(f"\nHold {sum(r[-3] for r in results)}, new {sum(r[-1] for r in results)}.")
    print(
        f"On {len(paired)} matched decisions, archived {sum(r[-2] for r in paired)}, new {sum(r[-1] for r in paired)}."
    )
    for name, values in zip(["Archived", VERSION], zip(*errors)):
        print(
            f"\n{name} across {len(values)} forecasts, MAE {sum(map(abs, values)) / len(values):.4f}, "
            f"RMSE {sqrt(sum(x * x for x in values) / len(values)):.4f}."
        )


if __name__ == "__main__":
    main()
