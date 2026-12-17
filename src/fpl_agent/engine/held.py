"""The held squad: the fifteen you own and the rules they are held under, read once.

One value from one capture - each player's squad position, element type, club, selling
price and armband multiplier; the bank, free transfers and the hit; the chip payload;
and the club limit FPL publishes in `game_config`. The transfer ranking and the chip
evaluation both take this rather than each querying `my_squad`, `my_state` and
`game_config` for themselves, which is how the chip rebuilds came to ignore the club
limit the transfers already honoured.

The club limit is the same kind of rule as the scoring weights: FPL publishes it and can
change it between seasons, so it is read from `game_config` - here, and nowhere else.

The rules a squad is held under are stated here once - who starts, what a bench slot is
worth, who can be bought, what the chip payload says - and `recommend`, `chips`, `squad`,
`brief` and `rivals` read them from here rather than each writing its own.
"""

import json
import sqlite3
from dataclasses import dataclass, replace
from typing import Any, Optional

from .warehouse import Capture

#: Squad positions 1-11 start; 12-15 are the bench.
STARTING_XI = 11
#: A bench player only scores through an automatic substitution, so a bench slot is worth
#: a fraction of the same points in the XI - to a transfer and to a rebuilt squad alike.
#: Without it the recommender happily proposes a large "gain" on a reserve goalkeeper,
#: which returns nothing. A stated assumption, to be fitted once outcomes exist.
BENCH_VALUE = 0.15
#: FPL statuses a player can be bought in: `a` available, `d` doubtful. The doubtful are
#: already discounted by FPL's own percentage in the projection; `i`, `s`, `u` and `n`
#: carry no percentage, project to zero, and are left out rather than trusted to.
BUYABLE = ("a", "d")
#: The club limit when no `game_config` was captured or it does not say.
DEFAULT_TEAM_LIMIT = 3

#: FPL's chip names, and what a person calls them.
CHIP_TITLES = {"bboost": "bench boost", "3xc": "triple captain",
               "freehit": "free hit", "wildcard": "wildcard"}


@dataclass(frozen=True)
class ChipState:
    """One chip as FPL reports it for the entry."""
    name: str
    status: str                  # available | active | played | unavailable
    start_event: Optional[int]
    stop_event: Optional[int]
    played_in: Optional[int]     # the gameweek it was played, if played
    chip_type: Optional[str] = None   # "transfer" or "team", when the payload says

    @property
    def title(self) -> str:
        return CHIP_TITLES.get(self.name, self.name)

    @property
    def suspends_hits(self) -> bool:
        """A transfer chip. Keyed on `chip_type` so a chip FPL adds keeps the
        distinction, with the two known names for a payload that omits the type. An
        active bench boost or triple captain changes what the squad scores, not what a
        move costs."""
        return self.chip_type == "transfer" or self.name in ("wildcard", "freehit")

    def open_in(self, gameweek: int) -> bool:
        """Whether the chip's window covers this gameweek."""
        after_start = self.start_event is None or gameweek >= self.start_event
        before_stop = self.stop_event is None or gameweek <= self.stop_event
        return after_start and before_stop

    def evaluable(self, gameweek: int) -> bool:
        """Available and inside its window: the only state worth a value."""
        return self.status == "available" and self.open_in(gameweek)

    def describe(self, gameweek: int) -> str:
        """The state in the reader's words, for the block."""
        if self.status == "played":
            return "played" + (f" in GW{self.played_in}" if self.played_in else "")
        if self.status == "active":
            return "active this gameweek"
        if self.status == "available" and not self.open_in(gameweek):
            if self.start_event and gameweek < self.start_event:
                return f"not until GW{self.start_event}"
            return "expired"
        return self.status


def chip_states(chips_json: Optional[str]) -> tuple[ChipState, ...]:
    """Every chip in FPL's `my-team` payload, in FPL's order; empty when nothing was
    stored or it cannot be read.

    The one parse of `my_state.chips`, which is stored verbatim: a list of objects
    carrying `name`, `chip_type`, `status_for_entry` ("unavailable", "available",
    "active" - the gameweek it is being used in - or "played"), `start_event`,
    `stop_event` and `played_by_entry`.
    """
    if not chips_json:
        return ()
    try:
        chips = json.loads(chips_json)
    except (TypeError, ValueError):
        return ()
    if not isinstance(chips, list):
        return ()
    states = []
    for chip in chips:
        if not isinstance(chip, dict) or "name" not in chip:
            continue
        played = chip.get("played_by_entry") or []
        states.append(ChipState(
            name=str(chip["name"]),
            status=str(chip.get("status_for_entry") or "unavailable"),
            start_event=_int(chip.get("start_event")),
            stop_event=_int(chip.get("stop_event")),
            played_in=_int(played[0]) if played else None,
            chip_type=chip.get("chip_type")))
    return tuple(states)


def _int(value: Any) -> Optional[int]:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


@dataclass(frozen=True)
class HeldPlayer:
    element_id: int
    name: str
    team_id: int
    element_type: int       # 1-4
    position: int           # squad slot, 1-15; 1-11 start
    selling_price: int      # tenths of a million
    multiplier: Optional[int]   # FPL's: 0 on the bench, 1 starting, 2 or 3 captained

    @property
    def starts(self) -> bool:
        return (self.position or 99) <= STARTING_XI


@dataclass(frozen=True)
class HeldSquad:
    snapshot_id: int
    players: tuple[HeldPlayer, ...]      # in squad position order
    bank: int
    free_transfers: Optional[int]        # None when the capture did not record it
    transfer_cost: Optional[int]
    chips: tuple[ChipState, ...]         # FPL's `my-team` chip payload, parsed
    team_limit: int                      # FPL's `squad_team_limit`
    entry_id: Optional[int] = None       # the FPL entry the capture logged in as
    remaining_transfers: Optional[int] = None
    opening_allowance: Optional[int] = None
    transfers_made: int = 0
    unlimited: bool = False
    previous_free_hit: bool = False
    restored_sales: Optional[dict[int, int]] = None
    restored_bank: Optional[int] = None

    @property
    def xi(self) -> tuple[HeldPlayer, ...]:
        return tuple(p for p in self.players if p.starts)

    @property
    def bench(self) -> tuple[HeldPlayer, ...]:
        return tuple(p for p in self.players if not p.starts)

    @property
    def active_transfer_chip(self) -> Optional[str]:
        """The transfer chip in play this gameweek, if any - the one that suspends hits."""
        return next((c.name for c in self.chips
                     if c.status == "active" and c.suspends_hits), None)

    @property
    def budget(self) -> int:
        """Bank plus what the held players sell for - never squad value, which is
        purchase-based and overstates it. What a rebuild can spend."""
        return self.bank + sum(p.selling_price for p in self.players)

    def club_counts(self) -> dict[int, int]:
        counts: dict[int, int] = {}
        for p in self.players:
            counts[p.team_id] = counts.get(p.team_id, 0) + 1
        return counts

    def with_move(self, move: Optional[dict[str, Any]]) -> "HeldSquad":
        """The squad after a recommended transfer: the incoming player takes the
        outgoing one's slot, bought at today's price, and the bank pays the difference.
        No move, or a move for a player not held, changes nothing.

        `move` is a `recommend.recommend` entry. Swaps are like-for-like, so the
        incoming player keeps the outgoing one's element type.
        """
        if not move:
            return self
        out_id, incoming = move["out"]["element_id"], move["in"]
        out = next((p for p in self.players if p.element_id == out_id), None)
        if out is None:
            return self
        # The slot comes with the swap; the armband does not.
        bought = replace(out, element_id=incoming["element_id"], name=incoming["name"],
                         team_id=incoming["team_id"], selling_price=incoming["now_cost"],
                         multiplier=None if out.multiplier is None else min(out.multiplier, 1))
        return replace(
            self, players=tuple(bought if p is out else p for p in self.players),
            bank=self.bank + out.selling_price - incoming["now_cost"])


def team_limit(conn: sqlite3.Connection) -> int:
    """FPL's club limit from the latest `game_config`, or the long-standing 3 when none
    was captured or it does not say."""
    row = conn.execute(
        "SELECT rules FROM game_config ORDER BY captured_at DESC LIMIT 1").fetchone()
    if not row:
        return DEFAULT_TEAM_LIMIT
    return int(json.loads(row["rules"]).get("squad_team_limit", DEFAULT_TEAM_LIMIT))


def previous_sales(conn, capture, entry, context):
    """Match the previous deadline squad to a saved purchase basis before reverting a Free Hit."""
    ids = set(json.loads(context["previous_players"] or "[]"))
    if len(ids) != 15 or context["previous_bank"] is None:
        return None
    # A previous Free Hit cannot be followed by another. For an ordinary week
    # the last matching pre-transfer capture preserves the original purchase prices.
    for (prior,) in conn.execute(
            """SELECT s.id FROM snapshot s JOIN my_state m ON m.snapshot_id=s.id
               WHERE s.id<? AND m.entry_id=? AND s.gameweek IN (?,?)
               AND (s.gameweek<>? OR m.transfers_made=0) ORDER BY s.id DESC""",
            (capture.id, entry, capture.gameweek, capture.gameweek - 1, capture.gameweek)):
        basis = list(conn.execute(
            """SELECT element_id, purchase_price, now_cost FROM my_squad m
               JOIN player_snapshot ps USING(element_id)
               WHERE m.snapshot_id=? AND ps.snapshot_id=?""", (prior, capture.id)))
        if {i for i, _, _ in basis} == ids and all(buy is not None for _, buy, _ in basis):
            return {i: min(now, buy + (now - buy) // 2) for i, buy, now in basis}
    return None


def read(conn: sqlite3.Connection, capture: Capture) -> Optional[HeldSquad]:
    """The capture's held squad, or None when it logged no squad (a market-only capture)."""
    rows = conn.execute(
        """SELECT ms.element_id, ms.position, ms.multiplier, ms.selling_price,
                  p.web_name, p.team_id, p.element_type
           FROM my_squad ms JOIN player p ON p.element_id = ms.element_id
           WHERE ms.snapshot_id = ? ORDER BY ms.position""", (capture.id,)).fetchall()
    if not rows:
        return None
    state = conn.execute("SELECT * FROM my_state WHERE snapshot_id = ?",
                         (capture.id,)).fetchone()
    settings = conn.execute(
        "SELECT settings FROM game_config ORDER BY captured_at DESC LIMIT 1").fetchone()
    cap = json.loads(settings["settings"]).get("transfers_cap") if settings else None
    made = state["transfers_made"] if state and "transfers_made" in state.keys() else None
    context = None
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name='transfer_context'").fetchone():
        context = conn.execute("SELECT * FROM transfer_context WHERE snapshot_id=?",
                               (capture.id,)).fetchone()
    chips = chip_states(state["chips"] if state else None)
    unlimited = bool(context and context["status"] == "unlimited"
                     and not any(c.status == "active" and c.suspends_hits for c in chips))
    opening = context["opening_allowance"] if context else None
    if opening is None and state and any(c.status == "active" and c.suspends_hits for c in chips):
        earlier = conn.execute(
            """SELECT opening_allowance FROM transfer_context t JOIN snapshot s ON s.id=t.snapshot_id
               JOIN my_state m ON m.snapshot_id=s.id WHERE s.id<? AND s.gameweek=?
               AND m.entry_id=? AND opening_allowance IS NOT NULL ORDER BY s.id LIMIT 1""",
            (capture.id, capture.gameweek, state["entry_id"])).fetchone() if context else None
        opening = earlier[0] if earlier else None
    free = state["free_transfers"] if state else None
    if unlimited:
        free = 15
    elif free is None and opening is not None:
        free = opening
    return HeldSquad(
        opening_allowance=opening, transfers_made=made or 0, unlimited=unlimited,
        previous_free_hit=bool(context and context["previous_chip"] == "freehit"),
        restored_bank=context["previous_bank"] if context else None,
        restored_sales=(previous_sales(conn, capture, state["entry_id"], context)
                        if context and state and (made or any(c.name=="freehit" and c.status=="active" for c in chips))
                        else None),
        remaining_transfers=max(0, cap - (made or 0)) if cap is not None else None,
        snapshot_id=capture.id,
        players=tuple(HeldPlayer(r["element_id"], r["web_name"], r["team_id"],
                                 r["element_type"], r["position"],
                                 r["selling_price"] or 0, r["multiplier"])
                      for r in rows),
        bank=(state["bank"] if state and state["bank"] is not None else 0),
        free_transfers=free,
        transfer_cost=state["transfer_cost"] if state else None,
        chips=chips,
        team_limit=team_limit(conn),
        entry_id=state["entry_id"] if state else None)
