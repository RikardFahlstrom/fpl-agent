"""Rival squads, and ownership measured against the people you actually play.

Global ownership is the wrong denominator. A player owned by 40% of the world but by
everyone in your six-person league is not a differential - skipping him is a risk, not
an edge. What matters is ownership *within your leagues*.

Rival squads are public once a gameweek has started, so this reads the same endpoint the
FPL site uses. Only classic private leagues are captured: FPL's `league_type` is 'x' for
those and 's' for the global ones, and the global ones are unusable here - "Overall" has
around 9.9 million entries.

    fpl-agent rivals --gameweek 2
"""

import argparse
import asyncio
import logging
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from .. import config
from . import held, storage, warehouse
from ..api.client import FPLClient
from ..api.headless_auth import authenticated_client
from ..api import account
from .projection import MODEL_VERSION

logger = logging.getLogger("fpl_rivals")

# FPL marks private/classic leagues 'x' and its own global ones 's'.
PRIVATE_LEAGUE_TYPE = "x"
# One standings page. Leagues larger than this are skipped by default: past a few dozen
# rivals the ownership signal stops being about anyone you are actually racing.
DEFAULT_MAX_RIVALS = 50
RIVAL_CONCURRENCY = 6


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def capturable_leagues(leagues: list[dict], max_rivals: int = DEFAULT_MAX_RIVALS,
                       include_global: bool = False) -> list[dict]:
    """The leagues worth capturing: private, and small enough to mean something.

    Takes the league list rather than /me/, which does not carry league membership.
    """
    keep = []
    for league in leagues:
        if not include_global and league.get("league_type") != PRIVATE_LEAGUE_TYPE:
            continue
        count = league.get("rank_count")
        if count is not None and count > max_rivals:
            logger.info("skipping %s (%s entries, above the %s cap)",
                        league.get("name"), count, max_rivals)
            continue
        keep.append(league)
    return keep


async def refresh_standings(conn: sqlite3.Connection, client: FPLClient, league: dict,
                            own_entry: Optional[int] = None,
                            max_rivals: int = DEFAULT_MAX_RIVALS) -> list[dict]:
    """Bring one league's table up to date: the `league` row and every rival's rank and
    total, and nothing about their picks.

    The cheap half of a rival capture, and the only writer of standings. Standings are
    public and never gated on a deadline - a table five days stale is not stale for want
    of a snapshot, it is stale because nothing asked - so this runs as part of every
    capture alongside the latest public picks. Returns the rows
    kept, so the picks capture can carry on from them.
    """
    league_id = league["id"]
    standings = await client.get_league_standings(league_id)
    results = (standings.get("standings") or {}).get("results") or []
    if not results:
        # Nothing came back, so nothing is written - `captured_at` is the evidence
        # `status` reads as "the table is current", and it must not say so of a table
        # that was not refreshed.
        logger.warning("league %s returned no standings; table left as it was", league_id)
        return []
    # The response knows the league's name and size; the caller may only know its id.
    about = standings.get("league") or {}
    conn.execute(
        "INSERT OR REPLACE INTO league VALUES (?, ?, ?, ?, ?)",
        (league_id, about.get("name") or league.get("name") or str(league_id),
         league.get("league_type") or about.get("league_type"),
         league.get("rank_count") or len(results), _now()),
    )
    if own_entry is not None:
        try:
            entry = await client.get_manager_entry(own_entry)
        except Exception as e:
            logger.warning("league %s: round-specific standings not captured: %s", league_id, e)
        else:
            gameweek = entry.get("current_event")
            if gameweek is None:
                logger.warning("league %s: entry has no current_event; round-specific standings "
                               "not captured", league_id)
            else:
                finished = warehouse.gameweeks(conn, MODEL_VERSION).get(gameweek).finished
                conn.executemany(
                    "INSERT OR REPLACE INTO league_standing VALUES (?,?,?,?,?,?,?,?,?)",
                    [(league_id, gameweek, r["entry"], r.get("rank"), r.get("last_rank"),
                      r.get("event_total"), r.get("total"), int(finished), _now())
                     for r in results],
                )
    results = [r for r in results if r.get("entry") != own_entry][:max_rivals]
    if results:
        # Membership is current state. Preserve historical squads and standings.
        conn.execute("DELETE FROM rival WHERE league_id = ?", (league_id,))
        conn.executemany(
            "INSERT OR REPLACE INTO rival VALUES (?, ?, ?, ?, ?, ?)",
            [(r["entry"], league_id, r.get("player_name"), r.get("entry_name"),
              r.get("rank"), r.get("total")) for r in results],
        )
    conn.commit()
    return results


def recorded_entry_id(conn: sqlite3.Connection) -> Optional[int]:
    """Your entry id as the latest snapshot recorded it, or None if no squad was ever
    captured. Read from the warehouse so the standings can be refreshed without a
    session; `/me/` is only needed to learn which leagues you are in."""
    capture = warehouse.with_squad(conn)
    holding = held.read(conn, capture) if capture else None
    return holding.entry_id if holding else None


async def refresh_known_standings(conn: sqlite3.Connection, client: FPLClient,
                                  wanted: Optional[list[int]] = None,
                                  max_rivals: int = DEFAULT_MAX_RIVALS) -> int:
    """Refresh the table of the `wanted` leagues, or of every league the warehouse
    already knows. Returns how many tables actually came back and were written.

    Needs no login. The first full `rivals` run recorded the league rows and the
    snapshot recorded your entry, and the standings endpoint is public - so a dead
    refresh token cannot take the table stale with it. A `wanted` id the warehouse has
    never seen is fetched anyway: the response carries the league's name.
    """
    if wanted:
        leagues = [{"id": league_id} for league_id in wanted]
    else:
        leagues = [dict(row) for row in conn.execute(
            "SELECT id, name, league_type, entry_count AS rank_count FROM league "
            "ORDER BY id")]
    if not leagues:
        return 0
    own_entry = recorded_entry_id(conn)
    if own_entry is None:
        logger.warning("no snapshot has recorded your own entry, so it cannot be told "
                       "apart from the rivals and is kept in the table")
    refreshed = 0
    for league in leagues:
        results = await refresh_standings(conn, client, league, own_entry, max_rivals)
        if results:
            refreshed += 1
            logger.info("league %s: standings refreshed, %s rivals",
                        league["id"], len(results))
    return refreshed


async def capture_league(conn: sqlite3.Connection, client: FPLClient, league: dict,
                         gameweek: int, max_rivals: int = DEFAULT_MAX_RIVALS,
                         own_entry: Optional[int] = None) -> int:
    """Record a league's members and their squads for the gameweek."""
    league_id = league["id"]
    results = await refresh_standings(conn, client, league, own_entry, max_rivals)
    if not results:
        return 0

    semaphore = asyncio.Semaphore(RIVAL_CONCURRENCY)

    async def picks(entry_id: int) -> tuple[int, list[dict]]:
        async with semaphore:
            try:
                data = await client.get_manager_gameweek_picks(entry_id, gameweek)
                return entry_id, data.get("picks") or []
            except Exception as e:
                # A manager who joined late has no picks for an early gameweek.
                logger.debug("picks for %s gw%s unavailable: %s", entry_id, gameweek, e)
                return entry_id, []

    captured = 0
    for entry_id, squad in await asyncio.gather(
            *(picks(r["entry"]) for r in results)):
        if len(squad) != 15 or len({p["element"] for p in squad}) != 15:
            logger.warning("Incomplete rival squad for GW%s", gameweek)
            continue
        conn.executemany(
            "INSERT OR REPLACE INTO rival_squad VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(entry_id, gameweek, p["element"], p.get("position"), p.get("multiplier"),
              1 if p.get("is_captain") else 0, 1 if p.get("is_vice_captain") else 0)
             for p in squad],
        )
        captured += 1

    conn.commit()
    logger.info("league %s (%s): %s rivals, %s squads for gw%s",
                league_id, league.get("name"), len(results), captured, gameweek)
    return captured


def league_ownership(conn: sqlite3.Connection, gameweek: int,
                     league_ids: Optional[list[int]] = None) -> dict[int, dict[str, float]]:
    """Ownership and effective ownership among rivals for a gameweek.

    Effective ownership counts a captain twice, because that is how much of the field's
    score a player actually drives: EO = (owners + captains) / managers.

    `league_ids` restricts the field to those leagues. Without it every captured rival
    counts, which blends leagues you care about with ones you do not.
    """
    scope = ""
    params: list[Any] = [gameweek]
    if league_ids:
        placeholders = ",".join("?" * len(league_ids))
        scope = (f" AND rs.entry_id IN (SELECT entry_id FROM rival "
                 f"WHERE league_id IN ({placeholders}))")
        params.extend(league_ids)

    total = conn.execute(
        f"SELECT COUNT(DISTINCT rs.entry_id) AS n FROM rival_squad rs "
        f"WHERE rs.gameweek = ?{scope}", params,
    ).fetchone()["n"]
    if not total:
        return {}

    ownership: dict[int, dict[str, float]] = {}
    for row in conn.execute(
        f"""SELECT rs.element_id,
                   COUNT(DISTINCT rs.entry_id) AS owners,
                   SUM(rs.is_captain) AS captains
            FROM rival_squad rs WHERE rs.gameweek = ?{scope}
            GROUP BY rs.element_id""",
        params,
    ):
        owners = row["owners"] or 0
        captains = row["captains"] or 0
        ownership[row["element_id"]] = {
            "owned_by": owners,
            "managers": total,
            "ownership": owners / total,
            "effective_ownership": (owners + captains) / total,
        }
    return ownership


async def _refresh_only(args) -> int:
    """`--standings-only`: the table, from a bare client, and nothing else.

    Exits 1 when no league is known, the way `settle` exits 1 with nothing to grade:
    the schedule only plans this step once a league row exists, so a 1 here from a run
    means something real rather than a host that has never run `rivals`.
    """
    conn = storage.connect(args.db)
    client = FPLClient()
    try:
        refreshed = await refresh_known_standings(
            conn, client, args.league or config.rival_leagues(), args.max_rivals)
        if not refreshed:
            logger.error("no table was refreshed: either no league is known - run "
                         "`make rivals` once, inside a deadline window, to record them, "
                         "or name one with --league - or the ones asked for returned "
                         "no standings")
            return 1
        return 0
    finally:
        await client.close()
        conn.close()


async def _run(args) -> int:
    try:
        wanted = set(args.league or config.require_rival_leagues())
    except LookupError as e:
        logger.error("%s", e)
        return 1
    if args.standings_only:
        return await _refresh_only(args)
    conn = storage.connect(args.db)
    client, authenticated = await authenticated_client()
    try:
        if not authenticated or not client.user_info:
            logger.error(
                "no authenticated session: league membership comes from /me/. "
                "Set FPL_AUTO_LOGIN with credentials or a cached session, or pass "
                "--league to name the leagues directly.")
            return 1
        own_entry = account.entry_id(client)

        # Picks become public when the round opens, before it can be graded.
        gameweek = args.gameweek
        if gameweek is None:
            entry = await client.get_manager_entry(own_entry)
            gameweek = entry.get("current_event")

        leagues = capturable_leagues(
            await account.leagues(client), args.max_rivals, args.include_global)
        leagues = [lg for lg in leagues if lg["id"] in wanted]
        if not leagues:
            logger.error("no capturable leagues; all are global or above the rival cap")
            return 1

        if gameweek is None:
            for league in leagues:
                await refresh_standings(conn, client, league, own_entry, args.max_rivals)
            logger.info("No public picks yet")
            return 0

        complete = True
        for league in leagues:
            captured = await capture_league(
                conn, client, league, gameweek, args.max_rivals, own_entry)
            expected = conn.execute(
                "SELECT COUNT(*) FROM rival WHERE league_id = ?", (league["id"],)).fetchone()[0]
            if captured < expected:
                logger.warning("Only %s of %s rival squads refreshed", captured, expected)
                complete = False

        ownership = league_ownership(conn, gameweek, [lg["id"] for lg in leagues])
        logger.info("%s players owned across your leagues in gw%s", len(ownership), gameweek)
        return 0 if complete else 1
    finally:
        await client.close()
        conn.close()


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Capture rival squads from your leagues.")
    parser.add_argument("--db", type=Path, default=storage.DEFAULT_DB_PATH)
    parser.add_argument("--gameweek", type=int, default=None)
    parser.add_argument("--max-rivals", type=int, default=DEFAULT_MAX_RIVALS)
    parser.add_argument("--league", type=int, action="append",
                        help=f"restrict to these league ids "
                             f"(default: ${config.RIVAL_LEAGUES_ENV})")
    parser.add_argument("--include-global", action="store_true",
                        help="also consider FPL's global leagues (usually far too large)")
    parser.add_argument("--standings-only", action="store_true",
                        help="refresh the league table only - no login, no picks; the "
                             "leagues are the ones the warehouse already knows")
    args = parser.parse_args(argv)

    config.load()

    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    return asyncio.run(_run(args))


if __name__ == "__main__":
    raise SystemExit(main())
