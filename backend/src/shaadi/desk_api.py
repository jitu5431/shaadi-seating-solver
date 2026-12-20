"""API routes of the page: draw a venue, keep the guest list, and run the seat requests.

    POST /weddings                               a new wedding from a drawn venue (201)
    GET  /events/{eventId}/board                 everything the organiser's page shows
    POST /events/{eventId}/venue                 save the drawn venue
    POST /events/{eventId}/guests                save the guest list
    POST /events/{eventId}/seats/free            free a guest's seat; the first in line gets it
    POST /events/{eventId}/requests/{requestId}  {"action": "seat" | "notify" | "remove"}
    GET  /join/{code}                            the public page: the wedding's name
    POST /join/{code}                            ask for a seat (201)
    GET  /join/{code}/{requestId}                where that request stands

The event id is the organiser's private link. Guests only ever get the join code, which
opens the three /join routes and nothing else.

Saving the venue or the guests keeps the seating while it is still valid, and drops it when
it is not (a table in use was removed, or a new guest has no seat): arrange again then.
"""

from __future__ import annotations

import re
import secrets
import unicodedata
from collections.abc import Mapping
from typing import Any

from . import desk
from .api import (
    FORBIDDEN_IN_NAMES,
    MAX_AGE,
    ApiError,
    Request,
    _body,
    _event_id,
    _int,
    _invalid,
    _not_found,
    _writable,
    endpoint,
)
from .evaluate import plan_metrics, table_loads, verify_plan
from .models import Event, Guest
from .ports import ConflictError, Item, new_session_id, now_iso, session_expiry
from .services import Services
from .workflow import compare_plans

WEDDING = "wedding"
LINK = "link"
REQUEST = "request#"
LARGE_BODY = 128 * 1024
MAX_FLOORS = 6
MAX_ITEMS = 200
MAX_SEATS = 30
MAX_GUESTS = 600
MAX_REQUESTS = 100
MAX_NOTICES = 3  # emails one request can cause
WIDTH, HEIGHT = 100, 60  # a floor, in drawing units
ITEM_TYPES = ("table", "food", "stage", "dance", "entrance", "stairs", "washroom", "area")
ITEM_FIELDS = {"id", "type", "x", "y", "w", "h", "label", "seats", "shape", "elders"}
ITEM_ID = re.compile(r"[A-Za-z0-9-]{1,20}")
GUEST_ID = re.compile(r"[GW][A-Za-z0-9]{1,20}")
JOIN_CODE = re.compile(r"[0-9a-f]{16}")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]{1,64}@([A-Za-z0-9-]{1,63}\.){1,8}[A-Za-z]{2,24}")


# ---- input ----


def _text(value: Any, what: str, limit: int, *, required: bool = True) -> str:
    """A short name. Links and markup are refused: names end up in emails to other people."""
    if value is None and not required:
        return ""
    text = value.strip() if isinstance(value, str) else None
    if (
        text is None
        or (required and not text)
        or len(text) > limit
        or any(c in ":/@<>" or unicodedata.category(c) in FORBIDDEN_IN_NAMES for c in text)
    ):
        raise _invalid(f"{what} must be {1 if required else 0} to {limit} characters, without : / @ < > or line breaks.")
    return text


def _list(data: Mapping[str, Any], name: str, low: int, high: int) -> list[Any]:
    value = data.get(name)
    if not isinstance(value, list) or not low <= len(value) <= high:
        raise _invalid(f"{name} must be a list of {low} to {high} entries.")
    return value


def _dict(value: Any, what: str, allowed: set[str]) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) - allowed:
        raise _invalid(f"{what} must be an object with only these fields: {', '.join(sorted(allowed))}.")
    return value


def _bool(data: Mapping[str, Any], name: str) -> bool:
    value = data.get(name, False)
    if not isinstance(value, bool):
        raise _invalid(f"{name} must be true or false.")
    return value


def _place(item: Mapping[str, Any], name: str, low: float, high: float) -> float:
    value = item.get(name)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise _invalid(f"{name} must be a number from {low} to {high}.")
    return round(value, 1)


def _item(raw: Any) -> Item:
    data = _dict(raw, "A venue item", ITEM_FIELDS)
    kind, item_id = data.get("type"), data.get("id")
    if kind not in ITEM_TYPES:
        raise _invalid(f"type must be one of {', '.join(ITEM_TYPES)}.")
    if not isinstance(item_id, str) or not ITEM_ID.fullmatch(item_id):
        raise _invalid("A venue item's id must be 1 to 20 letters, digits or '-'.")
    item: Item = {
        "id": item_id,
        "type": kind,
        "x": _place(data, "x", 0, WIDTH),
        "y": _place(data, "y", 0, HEIGHT),
        "w": _place(data, "w", 1, WIDTH),
        "h": _place(data, "h", 1, HEIGHT),
        "label": _text(data.get("label"), "A label", 40, required=False),
    }
    if kind == "table":
        shape = data.get("shape", "round")
        if shape not in ("round", "long"):
            raise _invalid("shape must be round or long.")
        item.update(seats=_int(data, "seats", None, 1, MAX_SEATS), shape=shape, elders=_bool(data, "elders"))
    return item


def _venue(raw: Any) -> Item:
    floors = []
    for value in _list(_dict(raw, "venue", {"floors"}), "floors", 1, MAX_FLOORS):
        data = _dict(value, "A floor", {"name", "stepFree", "items"})
        floors.append(
            {
                "name": _text(data.get("name"), "A floor's name", 40),
                "stepFree": _bool(data, "stepFree"),
                "items": [_item(i) for i in _list(data, "items", 0, MAX_ITEMS)],
            }
        )
    ids = [i["id"] for f in floors for i in f["items"]]
    if len(ids) > MAX_ITEMS:
        raise _invalid(f"A venue can have at most {MAX_ITEMS} items on all its floors.")
    if len(ids) != len(set(ids)):
        raise _invalid("Every venue item needs its own id.")
    if not any(i["type"] == "table" for f in floors for i in f["items"]):
        raise _invalid("Add at least one table to the venue.")
    return {"floors": floors}


def _guests(raw: list[Any], known: set[str]) -> list[Guest]:
    guests: list[Guest] = []
    groups: dict[str, str] = {}
    seen: set[str] = set()
    for value in raw:
        data = _dict(value, "A guest", {"id", "name", "age", "group", "wheelchair"})
        gid = data.get("id") or "G" + secrets.token_hex(5)
        if not isinstance(gid, str) or not GUEST_ID.fullmatch(gid) or gid in seen:
            raise _invalid("A guest's id must be one this API gave, used once; leave it out for a new guest.")
        if gid.startswith(desk.REQUEST_GUEST) and gid not in known:
            raise _invalid("A guest from a seat request is no longer on the list. Reload the page.")
        seen.add(gid)
        group = _text(data.get("group"), "A group's name", 60, required=False)
        # "sharma family" and "Sharma Family" are one group, under the first spelling.
        party = groups.setdefault(group.casefold(), group) if group else desk.SOLO + gid
        name = _text(data.get("name"), "A guest's name", 80)
        guests.append(
            Guest(gid, name, party, _int(data, "age", None, 0, MAX_AGE), uses_wheelchair=_bool(data, "wheelchair"))
        )
    return guests


def _phone(value: Any) -> str:
    """Digits with the country code, as wa.me wants them; ten digits are an Indian mobile number."""
    if value is None or value == "":
        return ""
    digits = re.sub(r"[\s()+-]", "", value) if isinstance(value, str) else ""
    digits = digits.removeprefix("00")
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if not re.fullmatch(r"[0-9]{10,15}", digits):
        raise _invalid("phone must be a mobile number: 10 digits, or with its country code.")
    return "91" + digits if len(digits) == 10 else digits


def _email(value: Any) -> str:
    if value is None or value == "":
        return ""
    if not isinstance(value, str) or len(value) > 254 or not EMAIL.fullmatch(value.strip()):
        raise _invalid("email must be an email address.")
    return value.strip()


# ---- storage ----


def _wedding(svc: Services, event_id: str) -> Item:
    wedding = svc.store.get_desk(event_id, WEDDING)
    if wedding is None:
        raise _not_found(f"There is no wedding {event_id!r}. It may have expired; start a new one.")
    return wedding


def _load(svc: Services, event_id: str) -> tuple[Item, Event, Item | None, list[Item]]:
    wedding = _wedding(svc, event_id)
    event = svc.store.load_event(event_id) or Event()
    plan = svc.store.latest_plan(event_id)
    if plan is not None and verify_plan(desk.seated_part(event, _standing(plan)), plan["assignments"]):
        plan = None  # read while another change was being saved
    return wedding, event, plan, svc.store.list_desk(event_id, REQUEST)


def _find_table(venue: Item, table_id: str) -> tuple[str, str]:
    """A table's name and its floor's name, for people."""
    for floor in venue["floors"]:
        for item in floor["items"]:
            if item["id"] == table_id:
                return item["label"] or f"Table {table_id.removeprefix('T')}", floor["name"]
    return table_id, ""


def _standing(plan: Item | None) -> list[str]:
    """The guests a plan leaves standing (too few seats); [] for plans from before that existed."""
    return list((plan or {}).get("standing") or [])


def _plan_record(event: Event, base: Item | None, assignments: dict[str, str], standing: list[str]) -> Item:
    metrics = plan_metrics(desk.seated_part(event, standing), assignments)
    return {
        "kind": "desk",
        "createdAt": now_iso(),
        "executionId": None,
        "parentVersion": None,
        "stage": "desk",
        "attempt": None,
        "party": None,
        "diff": compare_plans(base["assignments"] if base else {}, assignments),
        "status": "solved",
        "score": metrics["score"],
        "metrics": metrics,
        "reasons": [],
        "assignments": assignments,
        "standing": standing,
    }


def _replace(svc: Services, event_id: str, wedding: Item, event: Event, plan: Item | None) -> None:
    """Store a changed event, and its seating if that still holds."""
    svc.store.replace_event(event_id, event, expires_at=wedding["endsAt"])
    if plan is None:
        return
    ids = {g.id for g in event.guests}
    kept = {g: t for g, t in plan["assignments"].items() if g in ids}
    standing = [g for g in _standing(plan) if g in ids]
    if kept and not verify_plan(desk.seated_part(event, standing), kept):
        svc.store.save_plan(event_id, _plan_record(event, plan, kept, standing))


def _change_seats(
    svc: Services, event_id: str, event: Event, plan: Item, leaving: list[str], arriving: list[tuple[Guest, str]]
) -> None:
    """Save the next plan with some guests gone and others seated: all of it, or nothing. An
    arriving guest who was standing takes a seat; any other arriving guest is new."""
    listed = {g.id for g in event.guests}
    new = [g for g, _ in arriving if g.id not in listed]
    seated_now = {g.id for g, _ in arriving}
    standing = [g for g in _standing(plan) if g not in leaving and g not in seated_now]
    after = Event([*(g for g in event.guests if g.id not in leaving), *new], event.tables, event.rules)
    assignments = {g: t for g, t in plan["assignments"].items() if g not in leaving}
    assignments.update({g.id: t for g, t in arriving})
    problems = verify_plan(desk.seated_part(after, standing), assignments)
    if problems:
        raise ApiError(409, "conflict", f"That seat cannot be given: {problems[0]}")
    record = {**_plan_record(after, plan, assignments, standing), "parentVersion": plan["version"]}
    try:
        svc.store.save_plan(
            event_id,
            record,
            version=plan["version"] + 1,
            new_guests=new,
            first_position=len(event.guests) - len(leaving),
            removed_guests=leaving,
        )
    except ConflictError:
        raise ApiError(409, "conflict", "The seating changed meanwhile, so nothing was saved. Try again.") from None


# ---- notifications ----


def _message(wedding: Item, request: Item, table_id: str) -> str:
    table, floor = _find_table(wedding["venue"], table_id)
    return f"Hello {request['name']}, your seat at {wedding['name']} is confirmed: {table}, {floor}."


def _notify(svc: Services, event_id: str, wedding: Item, request: Item, table_id: str) -> str:
    """Email the person their table, and record how that went. Returns the notice's status."""
    tries = (request.get("notice") or {}).get("tries", 0)
    if not request["email"]:
        status = "no_email"
    elif tries >= MAX_NOTICES:
        raise ApiError(409, "conflict", f"{request['name']} has already been emailed {MAX_NOTICES} times.")
    else:
        status = svc.notifier.send(
            request["email"], f"Your seat at {wedding['name']}", _message(wedding, request, table_id)
        )
        tries += status != "off"
    notice = {"status": status, "tableId": table_id, "at": now_iso(), "tries": tries}
    svc.store.put_desk(event_id, REQUEST + request["id"], {**request, "notice": notice}, wedding["endsAt"])
    return status


# ---- what the page shows ----


def _board(svc: Services, event_id: str, filled: list[Item] | None = None) -> Item:
    """``filled``: the people this request just gave a seat, and how telling them went."""
    wedding, event, plan, requests = _load(svc, event_id)
    assignments = plan["assignments"] if plan else {}
    placed = {g.id for g in event.guests}

    def row(r: Item, points: int, why: list[str]) -> Item:
        gid = desk.guest_id(r)
        table = assignments.get(gid)
        party = desk.as_guest(event, r).party_id
        return {
            "id": r["id"],
            "name": r["name"],
            "age": r["age"],
            "wheelchair": r["wheelchair"],
            "group": r["group"],
            # The typed group was recognised: someone else on the guest list is in it.
            "groupFound": any(g.party_id == party and g.id != gid for g in event.guests),
            "email": r["email"],
            "phone": r["phone"],
            "createdAt": r["createdAt"],
            "status": "seated" if table else "confirmed" if gid in placed else "waiting",
            "tableId": table,
            "points": points,
            "why": why,
            "notice": r["notice"],
            "message": _message(wedding, r, table) if table else None,
        }

    line = [row(*x) for x in desk.rank(event, assignments, requests)]
    standing = [
        {"id": r["guestId"], "name": r["name"], "age": r["age"], "wheelchair": r["wheelchair"], "group": r["group"],
         "points": points, "why": why}
        for r, points, why in desk.rank(event, assignments, desk.standing_line(event, _standing(plan)))
    ]
    done = [row(r, 0, []) for r in requests if desk.guest_id(r) in placed]
    return {
        "eventId": event_id,
        "name": wedding["name"],
        "joinCode": wedding["joinCode"],
        "endsAt": wedding["endsAt"],
        "venue": wedding["venue"],
        "guests": [
            {
                "id": g.id,
                "name": g.name,
                "age": g.age,
                "group": desk.group_label(g.party_id),
                "wheelchair": g.uses_wheelchair,
            }
            for g in event.guests
        ],
        "assignments": assignments if plan else None,
        "seats": {"total": event.total_seats, "used": sum(table_loads(event, assignments).values())},
        "requests": [*line, *done],
        "standing": standing,
        "filled": filled or [],
    }


# ---- the organiser's routes ----


@endpoint("POST /weddings", max_body=LARGE_BODY)
def create_wedding(req: Request, svc: Services) -> tuple[int, Any]:
    """POST /weddings: a new wedding with its venue, under an unguessable id, kept for 7 days."""
    body = _body(req, ("name", "venue"))
    name = _text(body.get("name"), "The wedding's name", 80)
    venue = _venue(body.get("venue"))
    event_id, code = new_session_id(), secrets.token_hex(8)
    ends = session_expiry(event_id)
    svc.store.replace_event(event_id, Event(tables=desk.venue_tables(venue)), expires_at=ends)
    svc.store.put_desk(event_id, WEDDING, {"name": name, "joinCode": code, "venue": venue, "endsAt": ends}, ends)
    svc.store.put_desk(f"join-{code}", LINK, {"weddingId": event_id}, ends)
    return 201, _board(svc, event_id)


@endpoint("GET /events/{eventId}/board")
def get_board(req: Request, svc: Services) -> tuple[int, Any]:
    """GET /events/{eventId}/board: the venue, guests, seating and seat requests (first in line first)."""
    return 200, _board(svc, _event_id(req))


@endpoint("POST /events/{eventId}/venue", max_body=LARGE_BODY)
def save_venue(req: Request, svc: Services) -> tuple[int, Any]:
    """POST /events/{eventId}/venue: replace the venue. The seating stays if it still fits."""
    event_id = _event_id(req)
    _writable(svc, event_id)
    venue = _venue(_body(req, ("venue",)).get("venue"))
    wedding, event, plan, _ = _load(svc, event_id)
    wedding = {**wedding, "venue": venue}
    svc.store.put_desk(event_id, WEDDING, wedding, wedding["endsAt"])
    _replace(svc, event_id, wedding, Event(event.guests, desk.venue_tables(venue), event.rules), plan)
    return 200, _board(svc, event_id)


@endpoint("POST /events/{eventId}/guests", max_body=LARGE_BODY)
def save_guests(req: Request, svc: Services) -> tuple[int, Any]:
    """POST /events/{eventId}/guests: replace the guest list. The seating stays if it still fits."""
    event_id = _event_id(req)
    _writable(svc, event_id)
    raw = _list(_body(req, ("guests",)), "guests", 0, MAX_GUESTS)
    wedding, event, plan, requests = _load(svc, event_id)
    before = {g.id for g in event.guests}
    guests = _guests(raw, before)
    ids = {g.id for g in guests}
    rules = [r for r in event.rules if set(r.guest_ids) <= ids]
    _replace(svc, event_id, wedding, Event(guests, event.tables, rules), plan)
    for r in requests:
        if desk.guest_id(r) in before - ids:  # taken off the list: they must not rejoin the queue
            svc.store.delete_desk(event_id, REQUEST + r["id"])
    return 200, _board(svc, event_id)


@endpoint("POST /events/{eventId}/seats/free")
def free_seat(req: Request, svc: Services) -> tuple[int, Any]:
    """POST /events/{eventId}/seats/free: a guest is not coming. Their seat goes to the first
    person in line who fits it, and that person is told."""
    event_id = _event_id(req)
    _writable(svc, event_id)
    gid = _body(req, ("guestId",)).get("guestId")
    wedding, event, plan, requests = _load(svc, event_id)
    guest = event.guest_by_id().get(gid) if isinstance(gid, str) else None
    if guest is None or plan is None:
        raise _not_found("That guest has no seat.")
    table_id = plan["assignments"].get(guest.id)
    if table_id is None:
        raise _not_found("That guest has no seat: they are standing.")
    standing = [g for g in _standing(plan) if g != guest.id]
    waiting = [*desk.standing_line(event, standing), *(r for r in requests if desk.guest_id(r) != guest.id)]
    remaining = Event([g for g in event.guests if g.id != guest.id], event.tables, event.rules)
    seated = {g: t for g, t in plan["assignments"].items() if g != guest.id}
    chosen = desk.fill_table(remaining, seated, waiting, table_id, guest.seats)
    _change_seats(svc, event_id, event, plan, [guest.id], [(g, table_id) for _, g, _ in chosen])
    if guest.id.startswith(desk.REQUEST_GUEST):
        svc.store.delete_desk(event_id, REQUEST + guest.id.removeprefix(desk.REQUEST_GUEST))
    filled = [
        {
            "name": g.name,
            "tableId": table_id,
            "why": why,
            # A standing guest is at the venue already: the hosts show them their seat.
            "notice": "standing" if r.get("guestId") else _notify(svc, event_id, wedding, r, table_id),
        }
        for r, g, why in chosen
    ]
    return 200, _board(svc, event_id, filled)


@endpoint("POST /events/{eventId}/requests/{requestId}")
def act_on_request(req: Request, svc: Services) -> tuple[int, Any]:
    """POST /events/{eventId}/requests/{requestId}: give the person the best free seat and tell
    them ("seat"), tell them again ("notify"), or take the request off the list ("remove")."""
    event_id = _event_id(req)
    _writable(svc, event_id)
    action = _body(req, ("action",)).get("action")
    if action not in ("seat", "notify", "remove"):
        raise _invalid("action must be seat, notify or remove.")
    wedding, event, plan, requests = _load(svc, event_id)
    request = next((r for r in requests if r["id"] == req.path.get("requestId")), None)
    if request is None:
        raise _not_found("There is no such seat request.")
    gid = desk.guest_id(request)
    listed = gid in event.guest_by_id()
    if action == "remove":
        if listed:
            raise ApiError(409, "conflict", f"{request['name']} already has a place. Free their seat instead.")
        svc.store.delete_desk(event_id, REQUEST + request["id"])
        return 200, _board(svc, event_id)
    if plan is None:
        raise ApiError(409, "conflict", "Arrange the seating first. Then free seats can be given out.")
    if action == "notify":
        if not listed:
            raise ApiError(409, "conflict", f"{request['name']} has no seat yet.")
        _notify(svc, event_id, wedding, request, plan["assignments"][gid])
        return 200, _board(svc, event_id)
    if listed:
        raise ApiError(409, "conflict", f"{request['name']} already has a seat.")
    guest = desk.as_guest(event, request)
    table_id = desk.best_table(event, plan["assignments"], guest)
    if table_id is None:
        need = "No step-free table has two free places" if guest.uses_wheelchair else "There is no free seat"
        raise ApiError(409, "conflict", f"{need} for {guest.name}.")
    _change_seats(svc, event_id, event, plan, [], [(guest, table_id)])
    notice = _notify(svc, event_id, wedding, request, table_id)
    return 200, _board(svc, event_id, [{"name": guest.name, "tableId": table_id, "why": [], "notice": notice}])


# ---- the public routes ----


def _joined(req: Request, svc: Services) -> tuple[str, Item]:
    code = req.path.get("code", "")
    link = svc.store.get_desk(f"join-{code}", LINK) if JOIN_CODE.fullmatch(code) else None
    wedding = svc.store.get_desk(link["weddingId"], WEDDING) if link else None
    if link is None or wedding is None:
        raise _not_found("This link does not work any more. Ask the hosts for a new one.")
    return link["weddingId"], wedding


@endpoint("GET /join/{code}")
def get_join(req: Request, svc: Services) -> tuple[int, Any]:
    """GET /join/{code}: the wedding's name, for the page where people ask for a seat."""
    return 200, {"name": _joined(req, svc)[1]["name"]}


@endpoint("POST /join/{code}")
def request_seat(req: Request, svc: Services) -> tuple[int, Any]:
    """POST /join/{code}: ask for a seat. The organiser sees it in priority order."""
    body = _body(req, ("name", "age", "group", "wheelchair", "email", "phone"))
    request = {
        "id": secrets.token_hex(8),
        "name": _text(body.get("name"), "Your name", 80),
        "age": _int(body, "age", None, 0, MAX_AGE),
        "group": _text(body.get("group"), "Who you came with", 60, required=False),
        "wheelchair": _bool(body, "wheelchair"),
        "email": _email(body.get("email")),
        "phone": _phone(body.get("phone")),
        "createdAt": now_iso(),
        "notice": None,
    }
    if not request["email"] and not request["phone"]:
        raise _invalid("Give an email address or a phone number, so the hosts can tell you about your seat.")
    event_id, wedding = _joined(req, svc)
    if len(svc.store.list_desk(event_id, REQUEST)) >= MAX_REQUESTS:
        raise ApiError(409, "conflict", "The waiting list is full. Please speak to the hosts.")
    svc.store.put_desk(event_id, REQUEST + request["id"], request, wedding["endsAt"])
    return 201, {"requestId": request["id"], "status": "waiting"}


@endpoint("GET /join/{code}/{requestId}")
def get_request(req: Request, svc: Services) -> tuple[int, Any]:
    """GET /join/{code}/{requestId}: whether the person has a seat yet, and where."""
    event_id, _ = _joined(req, svc)
    wedding, event, plan, requests = _load(svc, event_id)
    request = next((r for r in requests if r["id"] == req.path.get("requestId")), None)
    if request is None:
        raise _not_found("This request is no longer on the list. Please speak to the hosts.")
    gid = desk.guest_id(request)
    table_id = plan["assignments"].get(gid) if plan else None
    table, floor = _find_table(wedding["venue"], table_id) if table_id else (None, None)
    status = "seated" if table_id else "confirmed" if gid in event.guest_by_id() else "waiting"
    return 200, {"name": request["name"], "status": status, "table": table, "floor": floor}
