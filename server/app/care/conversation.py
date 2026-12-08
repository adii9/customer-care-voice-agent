"""CareConversation: the per-contact core shared by voice calls and the text channel.

It owns the case record, the escalation guard, the analyst, the tools and the handover. The voice pipeline plugs it
into the Pipecat brain (turn notes, turn-done hook); the text channel drives the same LangGraph turn directly. Both get
identical guardrails and handovers, which is also what lets the scripted tests cover the voice agent's behaviour.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool
from loguru import logger

from app.care.analyst import Classifier, ConversationAnalyst
from app.care.handover import Handover, Summarizer, build_handover
from app.care.policy import EscalationGuard
from app.care.prompt import GREETING, HANDOVER_LINE, SYSTEM_PROMPT
from app.care.session import CareSession, Escalation
from app.care.store import Store
from app.care.systems import EnterpriseSystems
from app.care.tools import build_tools
from app.language import detect_language
from app.observability.masking import mask_text
from app.observability.tracing import CallTrace, Tracer
from app.orchestration.graph import CALL_CONTROL_TOOLS, FINAL_ROUND_NOTE, build_graph
from app.orchestration.memory import TOOL_FACTS_RULE, ToolMemory

EventSink = Callable[[dict], Awaitable[None]]


@dataclass
class CareDeps:
    """What a conversation needs from the outside world (all injectable for tests)."""
    chat_model: BaseChatModel  # the agent's model (streaming Claude in production)
    store: Store
    classify: Classifier | None = None  # analyst; None disables it
    summarize: Summarizer | None = None  # handover narrative; None uses the rules summary
    systems: EnterpriseSystems | None = None  # enterprise systems API (CRM, orders, chargers, warranty)
    languages: Sequence[str] = ("en",)
    default_language: str = "en"
    tracer: Tracer | None = None  # LangSmith; None = tracing off


_ORDER = re.compile(r"\b(?:ORD|order)[\s#:-]*(?:number\s*)?(?:is\s*)?(\d{4})\b", re.IGNORECASE)
_CHARGER = re.compile(r"\bCHG[\s-]*(\d{4})\b", re.IGNORECASE)
_PHONE = re.compile(r"\+?\d[\d\s().-]{8,18}\d")


def spoken_reference(text: str) -> str | None:
    """An order number, wallbox id or phone number in what the caller said (as a hint for the model to look up)."""
    if m := _ORDER.search(text or ""):
        return f"order ORD-{m.group(1)}"
    if m := _CHARGER.search(text or ""):
        return f"charger CHG-{m.group(1)}"
    if (m := _PHONE.search(text or "")) and 10 <= sum(ch.isdigit() for ch in m.group(0)) <= 15:
        return f"phone number {m.group(0).strip()}"
    return None


@dataclass
class _Control:
    end_requested: bool = False
    end_reason: str | None = None
    handover_task: asyncio.Task | None = None
    forced_line: str | None = None
    background: set = field(default_factory=set)


class CareConversation:
    def __init__(self, session: CareSession, deps: CareDeps, on_event: EventSink | None = None):
        self.session = session
        self.deps = deps
        self.guard = EscalationGuard(session)
        self.analyst = ConversationAnalyst(session, deps.classify, on_update=self._on_assessment,
                                           context=lambda: self.trace.context())
        self.tools: list[BaseTool] = build_tools(self)
        self.memory = ToolMemory()
        self.system_prompt = SYSTEM_PROMPT
        self.control = _Control()
        self._on_event = on_event
        self._last_checked: str | None = None
        self.handover: Handover | None = None
        self.trace = deps.tracer.call(session.id, session.channel) if deps.tracer else CallTrace.off(session.id,
                                                                                                   session.channel)

    def set_event_sink(self, sink: EventSink | None) -> None:
        self._on_event = sink

    # Greeting / language

    def greeting(self) -> str:
        return GREETING.get(self.deps.default_language, GREETING["en"])

    def language(self) -> str:
        agent = [t.text for t in self.session.transcript if t.role == "agent"]
        return detect_language(agent[-1]) if agent else self.deps.default_language

    # Turn hooks

    async def caller_said(self, text: str) -> None:
        """A complete caller turn (final transcript): record it, start the analyst."""
        self.session.add_turn("caller", text)
        logger.info(f"caller: {mask_text(text)}")
        self.analyst.schedule()
        await self.emit_case()

    async def agent_said(self, text: str) -> None:
        self.session.add_turn("agent", text)
        logger.info(f"agent: {mask_text(text)}")

    def notes_for_turn(self, caller_text: str) -> list[str]:
        """Policy notes for the turn the model is about to run, from the guard (checked once per caller text)."""
        if caller_text and caller_text != self._last_checked:
            self._last_checked = caller_text
            self.guard.check_utterance(caller_text)
        notes = self.guard.take_notes()
        if self.session.customer is None and (ref := spoken_reference(caller_text)):
            notes.append(f"[CONTEXT] The caller just gave a reference ({ref}). Call find_customer with it now, before "
                         "you say anything else, and don't ask for another identifier.")
        a = self.session.assessment
        if a.frustration in ("medium", "high") and self.session.status == "active":
            notes.append(f"[CONTEXT] Caller frustration: {a.frustration}. Acknowledge their feelings before facts.")
        return notes

    async def unclear_speech(self) -> None:
        self.guard.unclear_speech()

    async def _on_assessment(self) -> None:
        self.guard.check_assessment()
        await self.emit_case()

    # Escalation

    async def escalate(self, reason: str, priority: str, *, requested_by: str) -> str:
        """Open the handover (idempotent). The summary is built in the background; returns the handover id."""
        s = self.session
        if s.escalation is not None:
            return s.handover_id or ""
        triggers = [t.kind for t in self.guard.pending] or [k for k in s.triggers if k not in ("abuse",)]
        strongest = self.guard.strongest()
        if strongest is not None and _rank(strongest.priority) < _rank(priority):
            priority = strongest.priority  # the guard's read wins when it is more urgent
        s.escalation = Escalation(reason=reason, priority=priority, triggers=triggers, requested_by=requested_by)
        s.status = "escalated"
        s.handover_id = f"HO-{s.id[:8].upper()}"
        self.guard.clear()
        logger.info(f"escalating ({requested_by}, {priority}): {mask_text(reason)}")
        self.trace.event("Escalation", inputs={"reason": reason, "priority": priority, "triggers": triggers,
                                               "requested_by": requested_by},
                         outputs={"handover_id": s.handover_id})
        self.control.handover_task = asyncio.create_task(self._publish_handover(), name="handover")
        await self.emit_case()
        return s.handover_id

    async def _publish_handover(self) -> None:
        await self.analyst.wait(timeout=3.0)  # include the latest read of the caller's state if it is about to land
        try:
            with self.trace.context():
                self.handover = await build_handover(self.session, self.deps.summarize)
            await self.deps.store.save_handover(self.handover)
            await self._emit({"type": "handover", "handover_id": self.handover.id})
        except Exception:
            logger.exception("could not publish the handover")

    def _reply_language(self, reply: str | None) -> str:
        """The language for a fixed line: this turn's reply, else the caller's last words, else the call's."""
        if reply and reply.strip():
            return detect_language(reply)
        caller = self.session.caller_turns()
        return detect_language(caller[-1]) if caller else self.language()

    async def enforce(self, reply: str | None = None) -> str | None:
        """After a turn: if the guard demanded a handover and the model didn't do it, do it now.
        Returns the line to speak (or None). reply: what the model said this turn, if known."""
        if self.session.escalation is not None or not self.guard.must_escalate:
            return None
        t = self.guard.strongest()
        await self.escalate(t.reason, t.priority, requested_by="policy")
        line = HANDOVER_LINE.get(self._reply_language(reply), HANDOVER_LINE["en"])
        if t.kind == "safety":
            line = ("For your safety, please stop using the vehicle or charger and keep away from it, and call 112 "
                    "if there is fire, smoke or anyone hurt. " + line)
        return line

    async def fallback(self, why: str) -> str:
        """The AI itself failed (model errors): hand over rather than leave the caller stuck."""
        await self.escalate(f"AI fallback: {why}", "high", requested_by="fallback")
        return HANDOVER_LINE.get(self._reply_language(None), HANDOVER_LINE["en"])

    def request_end(self, reason: str) -> None:
        self.control.end_requested = True
        self.control.end_reason = reason

    async def finish(self, end_reason: str) -> None:
        """The contact is over: settle the case and store it."""
        s = self.session
        self.analyst.cancel()
        s.end_reason = end_reason
        if s.status == "active":
            s.status = "resolved" if self.control.end_requested else "ended"
        if self.control.handover_task is not None:
            await asyncio.wait({self.control.handover_task}, timeout=10)
        case = s.public_view() | {"transcript": [t.__dict__ for t in s.transcript], "end_reason": end_reason}
        try:
            await self.deps.store.save_case(case)
        except Exception:
            logger.exception("could not save the case")
        await self.emit_case()

    # Events to the caller's page / console

    async def emit_case(self) -> None:
        await self._emit({"type": "case", "case": self.session.public_view()})

    async def _emit(self, event: dict) -> None:
        if self._on_event is None:
            return
        try:
            await self._on_event(event)
        except Exception as e:  # noqa: BLE001 — a closed page must never break the call
            logger.debug(f"event not delivered: {e}")

    # Text channel: one full turn without audio (same graph, prompt, tools and guard as voice)

    async def text_turn(self, text: str) -> str:
        await self.caller_said(text)
        notes = self.notes_for_turn(text)
        messages = self._messages(notes)
        graph = build_graph(self.deps.chat_model, self.tools)
        turn = self.trace.next_turn()
        with self.trace.context():
            result = await graph.ainvoke({"messages": messages}, {"run_name": f"Turn {turn}",
                                                                  "metadata": {"turn": turn}})
        new = result["messages"][len(messages):]
        self._remember_tools(new)
        reply = " ".join(m.text.strip() for m in new if isinstance(m, AIMessage) and m.text.strip())
        forced = await self.enforce(reply)
        if forced:
            reply = f"{reply} {forced}".strip()
        if not reply:
            reply = "Sorry, could you say that again?"
        await self.agent_said(reply)
        return reply

    def _messages(self, notes: list[str]) -> list[BaseMessage]:
        msgs: list[BaseMessage] = [SystemMessage(f"{self.system_prompt}\n\n{TOOL_FACTS_RULE}")]
        msgs.append(HumanMessage("(caller connected)"))
        turns = self.session.transcript
        for t in turns[:-1]:
            msgs.append(HumanMessage(t.text) if t.role == "caller" else AIMessage(t.text))
        extra = list(notes)
        if facts := self.memory.render():
            extra.append(facts)
        last = turns[-1].text if turns else ""
        msgs.append(HumanMessage(content=[{"type": "text", "text": n} for n in extra] + [{"type": "text", "text": last}])
                    if extra else HumanMessage(last))
        return _merge_consecutive(msgs)

    def _remember_tools(self, new: list[BaseMessage]) -> None:
        calls = {c["id"]: c for m in new if isinstance(m, AIMessage) for c in m.tool_calls}
        for m in new:
            if isinstance(m, ToolMessage) and m.status != "error" and m.name not in CALL_CONTROL_TOOLS:
                args = calls.get(m.tool_call_id, {}).get("args", {})
                self.memory.record(m.name or "tool", args, m.text.replace(FINAL_ROUND_NOTE, ""))


def _rank(priority: str) -> int:
    return {"urgent": 0, "high": 1, "normal": 2}.get(priority, 2)


def _merge_consecutive(msgs: list[BaseMessage]) -> list[BaseMessage]:
    """Anthropic needs alternating roles: the greeting follows the seed user turn, so merge any same-role run."""
    out: list[BaseMessage] = []
    for m in msgs:
        if out and type(out[-1]) is type(m) and not isinstance(m, SystemMessage):
            prev = out[-1]
            content = _blocks(prev.content) + _blocks(m.content)
            out[-1] = type(m)(content=content)
        else:
            out.append(m)
    return out


def _blocks(content) -> list[dict]:
    if isinstance(content, str):
        return [{"type": "text", "text": content}] if content else []
    return list(content)
