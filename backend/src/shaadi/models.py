"""Domain model: guests, tables, rules and the event that holds them.

Domain rules that live here:

* Elders are guests aged ``ELDER_AGE`` (70) or more. ``Guest.is_elder`` is
  always derived from ``age``, so the two can never disagree. In standard mode
  an elder never sits at a draughty table.
* A wheelchair user takes ``WHEELCHAIR_SEATS`` (2) seat-equivalents at a table
  and may only sit at an accessible table. That figure is a configurable venue
  modelling assumption: see ``WHEELCHAIR_SEATS``.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

ELDER_AGE = 70
"""Guests this age or older are elders."""

WHEELCHAIR_SEATS = 2
"""Seat-equivalents a wheelchair user takes at a table.

A configurable venue modelling assumption: a wheelchair needs about the space of
two chairs at a round table of 10. Seat counts, validation, table loads and the
seat-imbalance score all read this one constant, so changing it here changes it
everywhere.
"""

Zone = Literal["warm", "normal", "draughty"]
ZONES: tuple[str, ...] = ("warm", "normal", "draughty")
RULE_TYPES: tuple[str, ...] = ("apart",)


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _require(data: Mapping[str, Any], key: str, where: str) -> Any:
    if key not in data:
        raise ValueError(f"{where} is missing '{key}'")
    return data[key]


def _mapping(value: object, where: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{where} must be a JSON object")
    return value


def _items(data: Mapping[str, Any], key: str) -> list[Any]:
    value = data.get(key, [])
    if not isinstance(value, list):
        raise ValueError(f"'{key}' must be a list")
    return value


def _non_empty_str(value: object) -> bool:
    return isinstance(value, str) and value != ""


@dataclass(frozen=True)
class Guest:
    id: str
    name: str
    party_id: str
    age: int
    is_elder: bool = field(init=False)
    uses_wheelchair: bool = False

    def __post_init__(self) -> None:
        if not _non_empty_str(self.id):
            raise ValueError(f"Guest id must be a non-empty string, got {self.id!r}")
        if not isinstance(self.name, str):
            raise ValueError(f"Guest {self.id}: name must be a string")
        if not _non_empty_str(self.party_id):
            raise ValueError(f"Guest {self.id}: party_id must be a non-empty string")
        if not _is_int(self.age) or not 0 <= self.age <= 120:
            raise ValueError(f"Guest {self.id}: age must be a whole number from 0 to 120, got {self.age!r}")
        if not isinstance(self.uses_wheelchair, bool):
            raise ValueError(f"Guest {self.id}: uses_wheelchair must be true or false, got {self.uses_wheelchair!r}")
        object.__setattr__(self, "is_elder", self.age >= ELDER_AGE)

    @property
    def seats(self) -> int:
        """Seat-equivalents this guest takes at a table."""
        return WHEELCHAIR_SEATS if self.uses_wheelchair else 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "party_id": self.party_id,
            "age": self.age,
            "is_elder": self.is_elder,
            "uses_wheelchair": self.uses_wheelchair,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], where: str = "guest") -> Guest:
        """Build a guest from JSON data. Any ``is_elder`` value is ignored: it comes from ``age``."""
        return cls(
            id=_require(data, "id", where),
            name=_require(data, "name", where),
            party_id=_require(data, "party_id", where),
            age=_require(data, "age", where),
            uses_wheelchair=data.get("uses_wheelchair", False),
        )


@dataclass(frozen=True)
class Table:
    id: str
    capacity: int
    zone: Zone = "normal"
    accessible: bool = False
    x: float = 0.0
    y: float = 0.0

    def __post_init__(self) -> None:
        if not _non_empty_str(self.id):
            raise ValueError(f"Table id must be a non-empty string, got {self.id!r}")
        if not _is_int(self.capacity) or self.capacity <= 0:
            raise ValueError(f"Table {self.id}: capacity must be a positive whole number, got {self.capacity!r}")
        if self.zone not in ZONES:
            raise ValueError(f"Table {self.id}: zone must be one of {', '.join(ZONES)}, got {self.zone!r}")
        if not isinstance(self.accessible, bool):
            raise ValueError(f"Table {self.id}: accessible must be true or false, got {self.accessible!r}")
        if not _is_number(self.x) or not _is_number(self.y):
            raise ValueError(f"Table {self.id}: x and y must be numbers")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "capacity": self.capacity,
            "zone": self.zone,
            "accessible": self.accessible,
            "x": self.x,
            "y": self.y,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], where: str = "table") -> Table:
        return cls(
            id=_require(data, "id", where),
            capacity=_require(data, "capacity", where),
            zone=data.get("zone", "normal"),
            accessible=data.get("accessible", False),
            x=data.get("x", 0.0),
            y=data.get("y", 0.0),
        )


@dataclass(frozen=True, kw_only=True)
class Rule:
    """A seating rule. Only ``apart`` exists: the two guests must sit at different tables."""

    type: str = "apart"
    guest_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        if isinstance(self.guest_ids, str) or not isinstance(self.guest_ids, (list, tuple)):
            raise ValueError(f"Rule guest_ids must be a list of two guest ids, got {self.guest_ids!r}")
        object.__setattr__(self, "guest_ids", tuple(self.guest_ids))
        if self.type not in RULE_TYPES:
            raise ValueError(f"Unknown rule type {self.type!r}; supported: {', '.join(RULE_TYPES)}")
        if len(self.guest_ids) != 2 or not all(_non_empty_str(g) for g in self.guest_ids):
            raise ValueError(f"An apart rule needs exactly two guest ids, got {list(self.guest_ids)!r}")

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.type, "guest_ids": list(self.guest_ids)}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], where: str = "rule") -> Rule:
        return cls(type=data.get("type", "apart"), guest_ids=_require(data, "guest_ids", where))


@dataclass
class Event:
    guests: list[Guest] = field(default_factory=list)
    tables: list[Table] = field(default_factory=list)
    rules: list[Rule] = field(default_factory=list)

    def guest_by_id(self) -> dict[str, Guest]:
        return {g.id: g for g in self.guests}

    def table_by_id(self) -> dict[str, Table]:
        return {t.id: t for t in self.tables}

    def parties(self) -> dict[str, list[Guest]]:
        """Guests grouped by party, in order of first appearance."""
        parties: dict[str, list[Guest]] = {}
        for g in self.guests:
            parties.setdefault(g.party_id, []).append(g)
        return parties

    @property
    def seats_needed(self) -> int:
        """Seat-equivalents for every guest (wheelchair users count double)."""
        return sum(g.seats for g in self.guests)

    @property
    def total_seats(self) -> int:
        return sum(t.capacity for t in self.tables)

    def to_dict(self) -> dict[str, Any]:
        return {
            "guests": [g.to_dict() for g in self.guests],
            "tables": [t.to_dict() for t in self.tables],
            "rules": [r.to_dict() for r in self.rules],
        }

    @classmethod
    def from_dict(cls, data: object) -> Event:
        root = _mapping(data, "Event data")
        return cls(
            guests=[Guest.from_dict(_mapping(g, f"guests[{i}]"), f"guests[{i}]") for i, g in enumerate(_items(root, "guests"))],
            tables=[Table.from_dict(_mapping(t, f"tables[{i}]"), f"tables[{i}]") for i, t in enumerate(_items(root, "tables"))],
            rules=[Rule.from_dict(_mapping(r, f"rules[{i}]"), f"rules[{i}]") for i, r in enumerate(_items(root, "rules"))],
        )


def load_event(path: str | Path) -> Event:
    return Event.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


def save_event(event: Event, path: str | Path) -> None:
    text = json.dumps(event.to_dict(), indent=2, ensure_ascii=False)
    Path(path).write_text(text + "\n", encoding="utf-8")
