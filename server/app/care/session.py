"""One contact's state: who the caller is, what the complaint is, what was done, and how the caller is feeling.

The case record is built up during the call by three writers: tools (customer, actions), the conversation analyst
(category, sentiment, confidence) and the escalation guard (triggers). It is what the human agent receives at
handover and what the caller's page shows live.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any

from app.care.backend import Backend, demo_backend

CATEGORIES = ("delivery_delay", "charging", "connected_services", "warranty_service", "other", "unclear")


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass
class Turn:
    role: str  # "caller" | "agent" | "system"
    text: str
    ts: str = field(default_factory=now_iso)


@dataclass
class Assessment:
    """The analyst's latest read of the conversation."""
    category: str = "unclear"
    sentiment: float = 0.0  # -1 (angry) .. 1 (happy)
    frustration: str = "low"  # low | medium | high
    confidence: float = 1.0  # how sure we are of what the caller needs
    customer_goal: str = ""
    entities: dict[str, str] = field(default_factory=dict)


@dataclass
class Escalation:
    reason: str
    priority: str  # urgent | high | normal
    triggers: list[str]
    requested_by: str  # "agent" (the model chose to) | "policy" (the guard forced it) | "fallback" (AI failure)
    ts: str = field(default_factory=now_iso)


@dataclass
class CareSession:
    channel: str = "browser"  # browser | text | phone
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    started_at: str = field(default_factory=now_iso)
    backend: Backend = field(default_factory=demo_backend, repr=False)
    customer: dict | None = None
    verified: bool = False
    transcript: list[Turn] = field(default_factory=list)
    assessment: Assessment = field(default_factory=Assessment)
    sentiment_history: list[float] = field(default_factory=list)
    actions: list[dict] = field(default_factory=list)  # what tools did: lookups and safe actions
    commitments: list[str] = field(default_factory=list)  # next steps promised to the caller
    triggers: list[str] = field(default_factory=list)  # guard triggers seen so far (kinds)
    escalation: Escalation | None = None
    status: str = "active"  # active | resolved | escalated | ended
    end_reason: str | None = None
    handover_id: str | None = None

    def add_turn(self, role: str, text: str) -> None:
        if text and text.strip():
            self.transcript.append(Turn(role, text.strip()))

    def caller_turns(self) -> list[str]:
        return [t.text for t in self.transcript if t.role == "caller"]

    def record_action(self, tool: str, summary: str, *, ok: bool = True, data: dict | None = None) -> None:
        self.actions.append({"tool": tool, "summary": summary, "ok": ok, "ts": now_iso(), **({"data": data} if data else {})})

    def commit(self, promise: str) -> None:
        if promise not in self.commitments:
            self.commitments.append(promise)

    def update_assessment(self, a: Assessment) -> None:
        self.assessment = a
        self.sentiment_history.append(a.sentiment)

    def public_view(self) -> dict[str, Any]:
        """What the caller's page and the console show live (no backend fixtures)."""
        c = self.customer
        return {
            "id": self.id, "channel": self.channel, "status": self.status, "started_at": self.started_at,
            "customer": {"id": c["id"], "name": c["name"]} if c else None, "verified": self.verified,
            "assessment": asdict(self.assessment), "actions": [{k: v for k, v in a.items() if k != "data"}
                                                              for a in self.actions],
            "commitments": list(self.commitments), "triggers": list(self.triggers),
            "escalation": asdict(self.escalation) if self.escalation else None, "handover_id": self.handover_id,
        }
