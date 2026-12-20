"""Ports: what the application needs from the outside world.

The handlers and workflows depend only on these interfaces. The adapters that
implement them live in their own modules, so the same code runs against
DynamoDB on AWS and against local stand-ins in tests.

    Store    DynamoStore (dynamo_store.py)
"""

from __future__ import annotations

from typing import Any, Protocol

from .models import Event

Item = dict[str, Any]


class Store(Protocol):
    """Storage for events (guests, tables and rules) and their plans."""

    def replace_event(self, event_id: str, event: Event) -> int: ...

    def load_event(self, event_id: str) -> Event | None: ...

    def latest_plan(self, event_id: str) -> Item | None: ...
