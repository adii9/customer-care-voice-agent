"""LangSmith tracing: every call as one trace, so you can watch what the agent did and why.

Off unless LANGSMITH_API_KEY is set; then nothing here touches the network and every method is a no-op.

On a voice call the trace tree looks like this (the agent's work is LangChain/LangGraph, which LangSmith traces on its
own once a parent run and client are in context):

    Voice call  (inputs: call id, channel; outputs: end reason, status, escalation, handover id)
    ├── Turn 1                LangGraph turn: agent → ChatAnthropic (Claude), tools → each tool call
    ├── Analyst               sentiment / intent read beside the turn (Claude)
    ├── Turn 2 …
    ├── Escalation            reason, priority, triggers, who asked (model / policy / fallback)
    └── Handover summary      the specialist's note (Claude)

Text-channel sessions have no end, so each text turn is its own trace; all of them (and voice calls) carry
metadata.thread_id = the session id, which LangSmith's Threads view groups on.

Inputs and outputs are PII-masked before they leave the process (emails, phone numbers, cards, VINs), the same rules
as the logs; set LANGSMITH_MASK_PII=false only for a project that is allowed to hold raw transcripts.
"""

from __future__ import annotations

from contextlib import nullcontext
from typing import Any

from loguru import logger

from app.observability.masking import mask_text


def mask_payload(value: Any) -> Any:
    """Mask every string inside a run's inputs/outputs (dicts, lists, message content blocks)."""
    if isinstance(value, str):
        return mask_text(value)
    if isinstance(value, dict):
        return {k: mask_payload(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [mask_payload(v) for v in value]
    return value


class Tracer:
    """The process-wide LangSmith client and project. Build it with `make_tracer`; None means tracing is off."""

    def __init__(self, client: Any, project: str, environment: str = "development"):
        self.client = client
        self.project = project
        self.environment = environment

    def call(self, session_id: str, channel: str) -> CallTrace:
        return CallTrace(self, session_id, channel)


def make_tracer(settings) -> Tracer | None:
    key = settings.langsmith_api_key.get_secret_value().strip()
    if not key:
        return None
    from langsmith import Client

    hide = mask_payload if settings.langsmith_mask_pii else None
    client = Client(api_key=key, api_url=settings.langsmith_endpoint or None, hide_inputs=hide, hide_outputs=hide)
    logger.info(f"LangSmith tracing on (project {settings.langsmith_project!r}, PII masking "
                f"{'on' if hide else 'off'})")
    return Tracer(client, settings.langsmith_project, settings.environment)


class CallTrace:
    """One contact's trace. With no tracer, every method does nothing (and `context()` is a nullcontext)."""

    def __init__(self, tracer: Tracer | None, session_id: str, channel: str):
        self._tracer = tracer
        self.session_id = session_id
        self.channel = channel
        self._root = None
        self._turns = 0

    @classmethod
    def off(cls, session_id: str = "", channel: str = "") -> CallTrace:
        return cls(None, session_id, channel)

    @property
    def enabled(self) -> bool:
        return self._tracer is not None

    @property
    def metadata(self) -> dict[str, Any]:
        return {"thread_id": self.session_id, "call_id": self.session_id, "channel": self.channel,
                "environment": self._tracer.environment if self._tracer else None}

    def next_turn(self) -> int:
        self._turns += 1
        return self._turns

    # The call's root run (voice calls)

    def start(self, name: str = "Voice call", inputs: dict | None = None) -> None:
        if not self.enabled or self._root is not None:
            return
        from langsmith.run_trees import RunTree

        try:
            self._root = RunTree(name=name, run_type="chain", inputs={"call_id": self.session_id,
                                                                    "channel": self.channel, **(inputs or {})},
                                 project_name=self._tracer.project, client=self._tracer.client,
                                 tags=["call", self.channel], extra={"metadata": self.metadata})
            self._root.post()
        except Exception as e:  # noqa: BLE001 — tracing must never break a call
            logger.warning(f"LangSmith: could not start the call trace: {e}")
            self._root = None

    def end(self, outputs: dict | None = None, error: str | None = None) -> None:
        root, self._root = self._root, None
        if root is None:
            return
        try:
            root.end(outputs=outputs or {}, error=error)
            root.patch()
        except Exception as e:  # noqa: BLE001
            logger.warning(f"LangSmith: could not close the call trace: {e}")

    # Context for everything traced inside the call

    def context(self):
        """Inside this block, LangChain/LangGraph runs (and @traceable functions) go to this call's trace: as children
        of the call's root run when it has one, else as their own traces tagged with the call's thread_id."""
        if not self.enabled:
            return nullcontext()
        from langsmith.run_helpers import tracing_context

        return tracing_context(enabled=True, client=self._tracer.client, project_name=self._tracer.project,
                               parent=self._root if self._root is not None else False, metadata=self.metadata,
                               tags=[self.channel])

    def event(self, name: str, inputs: dict, outputs: dict | None = None) -> None:
        """A step that isn't a model or tool run (an escalation), recorded as a finished child of the call."""
        if not self.enabled:
            return
        from langsmith.run_trees import RunTree

        try:
            if self._root is not None:
                run = self._root.create_child(name=name, run_type="chain", inputs=inputs, tags=["event"])
            else:
                run = RunTree(name=name, run_type="chain", inputs=inputs, project_name=self._tracer.project,
                              client=self._tracer.client, tags=["event", self.channel],
                              extra={"metadata": self.metadata})
            run.post()
            run.end(outputs=outputs or {})
            run.patch()
        except Exception as e:  # noqa: BLE001
            logger.warning(f"LangSmith: could not record {name}: {e}")
