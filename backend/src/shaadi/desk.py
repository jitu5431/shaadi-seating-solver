"""The seating desk: who came with whom, who gets a free seat first, and which seat.

Pure functions over the event, its plan (guest id -> table id) and the seat requests.

Priority points, highest first (ties go to whoever asked first):

    the person's age          an older person always outranks a younger one, all else equal
    + WHEELCHAIR_POINTS       uses a wheelchair
    + GROUP_POINTS            someone from their group already sits there

Only people without a seat are ever ranked. Hard rules are not points: a seat that breaks
one (no step-free access, too few places) is never offered.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from typing import Any

from .evaluate import table_loads
from .models import Event, Guest, Table
from .ports import Item

WHEELCHAIR_POINTS = 30
GROUP_POINTS = 25
REQUEST_GUEST = "W"  # guest ids made from a seat request: W + the request's id
SOLO = "solo:"  # party id of a guest who came without a group
FLOOR_OFFSET = 1000  # keeps tables on different floors far apart for the solver
_FILLER = frozenset({"family", "families", "parivar", "the", "and", "ji"})


def guest_id(request: Mapping[str, Any]) -> str:
    return REQUEST_GUEST + request["id"]


def venue_tables(venue: Mapping[str, Any]) -> list[Table]:
    """The solver's tables for a drawn venue. Tables kept for elders are its "warm" ones."""
    return [
        Table(
            id=item["id"],
            capacity=item["seats"],
            zone="warm" if item.get("elders") else "normal",
            accessible=bool(floor["stepFree"]),
            x=item["x"] + FLOOR_OFFSET * level,
            y=item["y"],
        )
        for level, floor in enumerate(venue["floors"])
        for item in floor["items"]
        if item["type"] == "table"
    ]


# ---- groups ----


def _words(text: str) -> frozenset[str]:
    words = frozenset(re.findall(r"[^\W_]+", text.casefold()))
    return words - _FILLER or words


def group_label(party_id: str) -> str:
    """What to call a group; "" for a guest who came alone."""
    return "" if party_id.startswith(SOLO) else party_id


def match_group(event: Event, text: str) -> str | None:
    """The party that "who did you come with?" means: a group's name, else a guest's full
    name, else the only group whose name contains every word. None if unknown or ambiguous."""
    wanted = _words(text)
    if not wanted:
        return None
    names = {p: _words(p) for p in event.parties() if not p.startswith(SOLO)}
    exact = [p for p, words in names.items() if words == wanted]
    if exact:
        return exact[0] if len(exact) == 1 else None
    by_guest = {g.party_id for g in event.guests if _words(g.name) == wanted}
    if by_guest:
        return by_guest.pop() if len(by_guest) == 1 else None
    partial = [p for p, words in names.items() if wanted < words]
    return partial[0] if len(partial) == 1 else None


def as_guest(event: Event, request: Mapping[str, Any]) -> Guest:
    """The guest a request becomes once seated, in the group they came with."""
    text = request["group"]
    party = (match_group(event, text) or text) if text else SOLO + guest_id(request)
    return Guest(guest_id(request), request["name"], party, request["age"], uses_wheelchair=request["wheelchair"])


# ---- priority ----


def group_tables(event: Event, assignments: Mapping[str, str], guest: Guest) -> set[str]:
    return {
        assignments[g.id]
        for g in event.guests
        if g.party_id == guest.party_id and g.id != guest.id and g.id in assignments
    }


def rank(
    event: Event, assignments: Mapping[str, str], requests: Sequence[Item], table_id: str | None = None
) -> list[tuple[Item, int, list[str]]]:
    """People without a place, first in line first, as (request, points, why). With ``table_id``
    the group points count only for that table: the order for one particular free seat."""
    placed = {g.id for g in event.guests}
    ranked = []
    for r in requests:
        if guest_id(r) in placed:
            continue
        guest = as_guest(event, r)
        at = group_tables(event, assignments, guest)
        points, why = guest.age, [f"Age {guest.age}"]
        if guest.uses_wheelchair:
            points += WHEELCHAIR_POINTS
            why.append("Wheelchair")
        if at and (table_id is None or table_id in at):
            points += GROUP_POINTS
            why.append("Group is already seated" if table_id is None else "Group sits at this table")
        ranked.append((r, points, why))
    return sorted(ranked, key=lambda x: (-x[1], x[0]["createdAt"], x[0]["id"]))


# ---- seats ----


def _allowed(guest: Guest, table: Table) -> bool:
    if guest.uses_wheelchair and not table.accessible:
        return False
    return not (guest.is_elder and table.zone == "draughty")


def best_table(event: Event, assignments: Mapping[str, str], guest: Guest) -> str | None:
    """The best free seat for one person, or None: beside their group, else (for an elder) an
    elders' table, else near their group; elders' tables are left for elders."""
    loads = table_loads(event, assignments)
    tables = event.table_by_id()
    beside = group_tables(event, assignments, guest)

    def cost(t: Table) -> tuple[Any, ...]:
        near = min((math.hypot(t.x - tables[b].x, t.y - tables[b].y) for b in beside), default=0.0)
        return (t.id not in beside, (t.zone == "warm") != guest.is_elder, near, loads[t.id], t.id)

    free = [t for t in event.tables if loads[t.id] + guest.seats <= t.capacity and _allowed(guest, t)]
    return min(free, key=cost).id if free else None


def fill_table(
    event: Event, assignments: Mapping[str, str], requests: Sequence[Item], table_id: str, seats: int
) -> list[tuple[Item, Guest, list[str]]]:
    """Who takes the ``seats`` just freed at a table, in priority order. A wheelchair place
    can go to two people; someone who does not fit is passed over and stays first in line."""
    table = event.table_by_id()[table_id]
    event = Event(list(event.guests), event.tables, event.rules)
    now = dict(assignments)
    chosen: list[tuple[Item, Guest, list[str]]] = []
    while seats > 0:
        for request, _, why in rank(event, now, requests, table_id):
            guest = as_guest(event, request)
            if guest.seats <= seats and _allowed(guest, table):
                break
        else:
            break
        seats -= guest.seats
        event.guests.append(guest)
        now[guest.id] = table_id
        chosen.append((request, guest, why))
    return chosen
