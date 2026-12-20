"""The seating desk: who came with whom, who gets a free seat first, and which seat.

Pure functions over the event, its plan (guest id -> table id) and the seat requests.

Priority points, highest first (ties go to whoever asked first):

    the person's age          an older person always outranks a younger one, all else equal
    + WHEELCHAIR_POINTS       uses a wheelchair
    + GROUP_POINTS            someone from their group already sits there

Only people without a seat are ever ranked. Hard rules are not points: a seat that breaks
one (no step-free access, too few places) is never offered.

When the venue has too few seats, ``choose_standing`` picks who stands: wheelchair users and
elders are seated first, then whole groups, and a group that does not fit leaves its youngest
standing. Standing guests wait in the same line as seat requests for any seat that frees up.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from typing import Any

from .evaluate import table_loads
from .models import Event, Guest, Table
from .ports import Item
from .validation import check_feasibility

WHEELCHAIR_POINTS = 30
GROUP_POINTS = 25
REQUEST_GUEST = "W"  # guest ids made from a seat request: W + the request's id
SOLO = "solo:"  # party id of a guest who came without a group
FLOOR_OFFSET = 1000  # keeps tables on different floors far apart for the solver
_FILLER = frozenset({"family", "families", "parivar", "the", "and", "ji"})


def guest_id(request: Mapping[str, Any]) -> str:
    """The guest a request is, or becomes once seated. A standing guest's line item names them."""
    return request.get("guestId") or REQUEST_GUEST + request["id"]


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


# ---- standing ----


def seated_part(event: Event, standing: Sequence[str]) -> Event:
    """The event without its standing guests (and without rules about them): what a plan seats."""
    out = set(standing)
    if not out:
        return event
    guests = [g for g in event.guests if g.id not in out]
    ids = {g.id for g in guests}
    return Event(guests, event.tables, [r for r in event.rules if set(r.guest_ids) <= ids])


def standing_line(event: Event, standing: Sequence[str]) -> list[Item]:
    """Standing guests as items of the line for freed seats. They were invited before anyone
    asked, so on equal points they come first (an empty createdAt sorts first)."""
    by_id = event.guest_by_id()
    return [
        {
            "id": "S" + gid,
            "guestId": gid,
            "name": by_id[gid].name,
            "age": by_id[gid].age,
            "wheelchair": by_id[gid].uses_wheelchair,
            "group": group_label(by_id[gid].party_id),
            "email": "",
            "phone": "",
            "createdAt": "",
            "notice": None,
        }
        for gid in standing
        if gid in by_id
    ]


def _points(guest: Guest) -> int:
    return guest.age + (WHEELCHAIR_POINTS if guest.uses_wheelchair else 0)


def choose_standing(event: Event) -> list[str]:
    """Who stands when the venue cannot seat everyone; [] when it can. Deterministic.

    1. Wheelchair users and elders, highest points first, each while the rest still fits.
    2. Groups: those already partly seated first, then by their highest points. A whole group
       if it fits, else its members one by one, highest points first: the youngest stand.
    """
    if check_feasibility(event).ok:
        return []
    ids: set[str] = set()  # the guests who get a seat

    def take(guests: list[Guest]) -> bool:
        """Seat these guests too, if everyone chosen so far still fits."""
        trial = ids | {g.id for g in guests}
        if not check_feasibility(seated_part(event, [g.id for g in event.guests if g.id not in trial])).ok:
            return False
        ids.update(trial)
        return True

    by_points = lambda g: (-_points(g), g.id)  # noqa: E731
    for guest in sorted((g for g in event.guests if g.uses_wheelchair or g.is_elder), key=by_points):
        take([guest])
    groups = sorted(
        event.parties().items(),
        key=lambda kv: (not any(g.id in ids for g in kv[1]), -max(_points(g) for g in kv[1]), kv[0]),
    )
    for _, members in groups:
        rest = [g for g in members if g.id not in ids]
        if rest and not take(rest):
            for guest in sorted(rest, key=by_points):
                take([guest])
    return [g.id for g in event.guests if g.id not in ids]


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
    if request.get("guestId"):  # a standing guest: already on the list, in their own group
        return event.guest_by_id()[request["guestId"]]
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
        gid = guest_id(r)
        # Seated, or (for a request) already made a guest. A standing guest is on the list but has no seat.
        if gid in assignments or (gid in placed and not r.get("guestId")):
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
        if not request.get("guestId"):
            event.guests.append(guest)
        now[guest.id] = table_id
        chosen.append((request, guest, why))
    return chosen
