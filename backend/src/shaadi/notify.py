"""Notifier port: tells a person that they have a seat.

SesNotifier sends email with Amazon SES from MAIL_FROM (an address verified in SES). Without
MAIL_FROM nothing is sent, and the result says so ("off"); the organiser can still use the
one-tap WhatsApp link the page builds. A failed email never undoes a seat.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any, Protocol

from .aws_errors import error_code, is_aws_error
from .logs import log_event

LOG = logging.getLogger(__name__)


class Notifier(Protocol):
    def send(self, to: str, subject: str, text: str) -> str:
        """Send one email. Returns "sent", "failed" or "off" (email is not set up)."""
        ...


class NoNotifier:
    def send(self, to: str, subject: str, text: str) -> str:
        return "off"


class SesNotifier:
    def __init__(self, sender: str, client: Any = None) -> None:
        self.sender = sender
        self._client = client

    def send(self, to: str, subject: str, text: str) -> str:
        if self._client is None:
            import boto3  # pyright: ignore[reportMissingImports]

            from .dynamo_store import client_config

            self._client = boto3.client("sesv2", config=client_config())
        try:
            self._client.send_email(
                FromEmailAddress=self.sender,
                Destination={"ToAddresses": [to]},
                Content={"Simple": {"Subject": {"Data": subject}, "Body": {"Text": {"Data": text}}}},
            )
        except Exception as exc:
            if not is_aws_error(exc):
                raise
            # SES names the address in its message, so only the error code is logged.
            log_event(LOG, "email failed", level=logging.WARNING, error_code=error_code(exc), error_type=type(exc).__name__)
            return "failed"
        return "sent"


def from_env(env: Mapping[str, str]) -> Notifier:
    sender = (env.get("MAIL_FROM") or "").strip()
    return SesNotifier(sender) if sender else NoNotifier()
