"""Simulated SMS: no network, for local runs, tests and the public demo."""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class SentMessage:
    to_e164: str
    body: str
    client_reference: str
    message_id: str


@dataclass
class SimulatedSMS:
    """Accepts every message and keeps it in memory. Ids start with ``SIM`` so the
    UI can say a message was simulated, not delivered."""

    name: str = "simulated"
    sent: list[SentMessage] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def send(self, *, to_e164: str, body: str, client_reference: str) -> str:
        message_id = f"SIM{uuid.uuid4().hex[:24]}"
        with self._lock:
            self.sent.append(SentMessage(to_e164, body, client_reference, message_id))
        return message_id
