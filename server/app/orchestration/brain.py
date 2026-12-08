"""LangGraphBrain: the Pipecat processor that takes the LLM service's place and runs the LangGraph turn.

Frames in:  LLMContextFrame (a caller turn is complete), InterruptionFrame (barge-in), End/Cancel.
Frames out: LLMFullResponseStartFrame, LLMTextFrame chunks, LLMFullResponseEndFrame, plus a filler
            TTSSpeakFrame while tools run, and ErrorFrame upstream when the model fails.

Latency-driven details:
- Text chunks are pushed as soon as the model streams them; TTS starts on the first sentence.
- When the model starts a tool call, the filler is spoken at once (unless the model already said
  something this turn) and the response is ended. Ending it flushes the TTS sentence buffer — Pipecat
  holds a sentence until it sees the next word — so text said before a tool call is spoken now rather
  than after the lookup. The next agent round opens a new response. (A filler pushed as LLMTextFrame
  would sit in that same buffer, which is why it is a TTSSpeakFrame; Pipecat speaks those at once
  and, inside an LLM response, commits them to the context with it.)
- An interruption cancels the running graph immediately (model stream and tools); nothing more is
  pushed for that turn, the assistant aggregator has already closed it.
- Tool facts from earlier turns go into the caller's latest message as <tool_facts>, never the system
  prompt. Cache breakpoints: the stable system prompt, and the message before the latest caller one.
- TTSSpeakFrames that arrive while a response streams (time-limit goodbye, fallback line, policy lines) are held
  and pushed after the response ends.
"""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool
from loguru import logger
from pipecat.frames.frames import (
    CancelFrame,
    EndFrame,
    Frame,
    InterruptionFrame,
    LLMContextFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    TTSSpeakFrame,
    UserTurnResponseCancelFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor, FrameProcessorSetup

from app.language import LANGUAGE_NAMES, detect_language, phrase
from app.orchestration.fillers import FillerRotator
from app.orchestration.graph import CALL_CONTROL_TOOLS, FINAL_ROUND_NOTE, build_graph
from app.orchestration.limits import TURN_TOOL_BUDGET_S
from app.orchestration.memory import TOOL_FACTS_RULE, ToolMemory

ToolsSource = Sequence[BaseTool] | Callable[[], Awaitable[Sequence[BaseTool]]]
# Tools that end or steer the call rather than look something up: no "let me check" for these.
SILENT_TOOLS = CALL_CONTROL_TOOLS
END_FRAME_WAIT_S = 15.0
CACHE_CONTROL = {"type": "ephemeral"}


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = [p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text"]
        return " ".join(p.strip() for p in parts if p and p.strip())
    return ""


def context_to_messages(messages: Sequence[Any]) -> tuple[list[str], list[BaseMessage]]:
    """Pipecat context messages → (extra system texts, LangChain user/assistant messages).

    Only spoken text is kept: provider-specific messages, tool messages and non-text parts are dropped.
    """
    system: list[str] = []
    out: list[BaseMessage] = []
    for m in messages:
        if not isinstance(m, dict):
            continue
        text = _content_text(m.get("content"))
        if not text:
            continue
        role = m.get("role")
        if role in ("system", "developer"):
            system.append(text)
        elif role == "user":
            out.append(HumanMessage(text))
        elif role == "assistant":
            out.append(AIMessage(text))
    return system, out


def language_note(language: str) -> str:
    """Put on the latest caller message of a bilingual agent's turn (the # Language block of the prompt explains it):
    the language of the agent's own last reply, a reminder and not an order. It stays in front of the model through
    every tool round, where the newest message is an English tool result."""
    return f"[You last replied in {LANGUAGE_NAMES.get(language, language)}.]"


@dataclass
class _Turn:
    task: asyncio.Task | None = None
    end_on_cancel: bool = True
    pending_calls: dict[str, dict] = field(default_factory=dict)


class LangGraphBrain(FrameProcessor):
    def __init__(self, *, model: BaseChatModel, system_prompt: str, current_language: Callable[[], str],
                 tools: ToolsSource = (), memory: ToolMemory | None = None,
                 fillers: FillerRotator | None = None, max_tool_rounds: int = 3, tool_budget_s: float = TURN_TOOL_BUDGET_S,
                 run_config: RunnableConfig | None = None,
                 on_turn_done: Callable[[], Awaitable[None]] | None = None,
                 on_turn_cancelled: Callable[[], None] | None = None,
                 prompt_caching: bool = True, languages: Sequence[str] = (), default_language: str = "en",
                 turn_notes: Callable[[str], Sequence[str]] | None = None,
                 tracing: Callable[[], AbstractContextManager] | None = None,
                 **kwargs):
        """on_turn_done runs after a turn completes (not when it is cancelled); on_turn_cancelled runs
        when an interruption or a newer turn cancels one, e.g. to withdraw an end_call it made.

        languages / default_language: the model decides each reply's language (the # Language block of the prompt).
        A bilingual agent (two or more languages) says the filler in the language of its own last reply and puts a
        note naming it on the latest caller message, so tool rounds don't make it drift.

        tracing: entered around each turn (the call's LangSmith context), so the turn's graph run, Claude calls and
        tool calls land in the call's trace as "Turn N"."""
        super().__init__(**kwargs)
        # turn_notes: per-turn notes from the policy guard and analyst (escalation required, caller frustrated),
        # put on the latest caller message next to tool facts, never in the cached system prompt.
        self._turn_notes = turn_notes
        self._model = model
        self._system_prompt = system_prompt
        self._current_language = current_language
        self._tools = tools
        self.memory = memory or ToolMemory()
        self._fillers = fillers or FillerRotator()
        self._max_tool_rounds = max_tool_rounds
        self._tool_budget_s = tool_budget_s
        self._run_config: RunnableConfig = dict(run_config or {})
        self._on_turn_done = on_turn_done
        self.last_turn_failed = False  # read by the pipeline: two failed turns in a row hand the caller to a person
        self._on_turn_cancelled = on_turn_cancelled
        self._prompt_caching = prompt_caching
        self._languages = tuple(dict.fromkeys(languages))
        self._default_language = default_language
        self._graphs: dict[tuple[int, ...], Any] = {}
        self._turn: _Turn | None = None
        self._response_open = False
        # TTSSpeakFrames (time-limit goodbye, fallback line, policy lines) that arrive mid-response wait for its end,
        # so they are spoken after the response rather than spliced into it.
        self._held: list[tuple[Frame, FrameDirection]] = []
        self._tracing_context = None  # Pipecat's per-pipeline turn spans (set when tracing is on)
        self._langsmith = tracing or nullcontext
        self._turns = 0

    def can_generate_metrics(self) -> bool:
        return True

    async def setup(self, setup: FrameProcessorSetup):
        await super().setup(setup)
        self._tracing_context = setup.tracing_context if setup.enable_tracing else None

    # Pipecat side

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, LLMContextFrame):
            extra_system, history = context_to_messages(frame.context.get_messages())
            await self._cancel_turn(end_response=True)
            self._start_turn(extra_system, history)
        elif isinstance(frame, (InterruptionFrame, UserTurnResponseCancelFrame, CancelFrame)):
            await self._cancel_turn(end_response=False)
            await self.push_frame(frame, direction)
            if not isinstance(frame, CancelFrame):
                await self._flush_held()
        elif isinstance(frame, EndFrame):
            await self._finish_turn()
            await self._flush_held()
            await self.push_frame(frame, direction)
        elif isinstance(frame, TTSSpeakFrame) and self._response_open:
            self._held.append((frame, direction))
        else:
            await self.push_frame(frame, direction)

    async def cleanup(self):
        await self._cancel_turn(end_response=False)
        await super().cleanup()

    def _start_turn(self, extra_system: list[str], history: list[BaseMessage]) -> None:
        turn = _Turn()
        turn.task = self.create_task(self._run_turn(turn, extra_system, history), name="langgraph_turn")
        self._turn = turn

    async def _cancel_turn(self, *, end_response: bool) -> None:
        turn, self._turn = self._turn, None
        if turn is None or turn.task is None or turn.task.done():
            return
        turn.end_on_cancel = end_response
        await self.cancel_task(turn.task, timeout=1.0)

    async def _finish_turn(self) -> None:
        """EndFrame: let a running turn finish speaking (bounded), the way an inline LLM service would."""
        turn = self._turn
        if turn is None or turn.task is None or turn.task.done():
            return
        await asyncio.wait({turn.task}, timeout=END_FRAME_WAIT_S)
        await self._cancel_turn(end_response=True)

    async def _open_response(self) -> None:
        if not self._response_open:
            self._response_open = True
            await self.push_frame(LLMFullResponseStartFrame())

    async def _close_response(self) -> None:
        if self._response_open:
            await self.push_frame(LLMFullResponseEndFrame())
            self._response_open = False  # after the push: frames arriving meanwhile are still held
            await self._flush_held()

    async def _flush_held(self) -> None:
        while self._held and not self._response_open:
            frame, direction = self._held.pop(0)
            await self.push_frame(frame, direction)

    # LangGraph side

    async def _resolve_tools(self) -> list[BaseTool]:
        tools = self._tools
        if callable(tools):
            tools = await tools()
        return list(tools)

    def _graph_for(self, tools: list[BaseTool]):
        key = tuple(id(t) for t in tools)
        if key not in self._graphs:
            self._graphs[key] = build_graph(self._model, tools, max_tool_rounds=self._max_tool_rounds,
                                            tool_budget_s=self._tool_budget_s)
        return self._graphs[key]

    def system_message(self, extra_system: Sequence[str] = ()) -> SystemMessage:
        # Stable text only, with cache breakpoint 1 (tools + system). Tool facts never go here.
        stable: dict[str, Any] = {"type": "text", "text": f"{self._system_prompt}\n\n{TOOL_FACTS_RULE}"}
        if self._prompt_caching:
            stable["cache_control"] = CACHE_CONTROL
        return SystemMessage(content=[stable] + [{"type": "text", "text": t} for t in extra_system])

    @property
    def bilingual(self) -> bool:
        return len(self._languages) >= 2

    def turn_language(self, history: Sequence[BaseMessage]) -> str:
        """The language this turn starts in. Bilingual agents: the language of the agent's own last reply in the
        history (the model's last decision), or the default before it has spoken. Others use current_language."""
        if not self.bilingual:
            return self._current_language()
        replies = [m.text for m in history if isinstance(m, AIMessage) and m.text.strip()]
        return detect_language(replies[-1]) if replies else self._default_language

    def build_messages(self, extra_system: Sequence[str], history: list[BaseMessage]) -> list[BaseMessage]:
        """System prompt + spoken history; tool facts and (bilingual agents) the agent's last language prepended to the
        latest caller message; cache breakpoint 2 on the message before it (the last one that is the same next
        turn)."""
        messages: list[BaseMessage] = [self.system_message(extra_system), *history]
        users = [i for i, m in enumerate(messages) if isinstance(m, HumanMessage)]
        if not users:
            return messages
        last = users[-1]
        notes = [language_note(self.turn_language(history))] if self.bilingual else []
        if self._turn_notes is not None:
            notes.extend(n for n in self._turn_notes(messages[last].text) if n)
        if facts := self.memory.render():
            notes.append(facts)
        if notes:
            messages[last] = HumanMessage(content=[{"type": "text", "text": n} for n in notes] +
                                                  [{"type": "text", "text": messages[last].text}])
        if self._prompt_caching and last > 1:
            prev = messages[last - 1]
            messages[last - 1] = type(prev)(content=[{"type": "text", "text": prev.text,
                                                      "cache_control": CACHE_CONTROL}])
        return messages

    async def _run_turn(self, turn: _Turn, extra_system: list[str], history: list[BaseMessage]) -> None:
        cancelled = False
        failed = False
        spoke = False
        first_round = True
        round_has_tool_call = False
        waiting_first_output = True
        lookup_tool_called = False  # a tool other than call control (end_call) was called this turn
        silent_tool_called = False  # end_call: the turn may legitimately end without a word
        answered_after_tools = False

        async def first_output():
            nonlocal waiting_first_output
            if waiting_first_output:
                waiting_first_output = False
                await self.stop_ttfb_metrics()

        try:
            await self.start_processing_metrics()
            await self.start_ttfb_metrics()
            await self._open_response()
            tools = await self._resolve_tools()
            graph = self._graph_for(tools)
            language = self.turn_language(history)
            state = {"messages": self.build_messages(extra_system, history)}
            self._turns += 1
            config: RunnableConfig = {**self._run_config, "run_name": f"Turn {self._turns}",
                                      "metadata": {**self._run_config.get("metadata", {}), "turn": self._turns}}
            with self._langsmith():
                # While the model may still call a lookup tool, each agent message's text is held until the message
                # is complete. If it calls a lookup, that text is dropped: with thinking off the model sometimes
                # writes its reasoning there ("Need to check the 6 PM slot…"), and the caller hears our holding
                # phrase instead. Text next to call-control tools (end_call's goodbye) is spoken. Holding costs the
                # message's generation time before the first audio (measured: ~0.1 s Haiku 5.5, ~0.2-0.4 s Sonnet
                # 5.5), so when no lookup can follow (no lookup tools, or the turn's tool rounds are used up, where
                # the graph answers with tool_choice "none") the text streams straight to TTS instead.
                lookup_possible = any(t.name not in SILENT_TOOLS for t in tools)
                rounds_done = 0
                pending: list[str] = []
                message_calls_lookup = False
                async for mode, data in graph.astream(state, config,
                                                      stream_mode=["messages", "updates"]):
                    if mode == "updates":
                        for node, update in data.items():
                            self._record_tools(turn, node, update)
                            if node == "agent":  # the message is complete: speak it unless it was a lookup
                                if pending and not message_calls_lookup:
                                    await self._open_response()
                                    await first_output()
                                    for chunk in pending:
                                        await self.push_frame(LLMTextFrame(chunk))
                                    spoke = True
                                    answered_after_tools = answered_after_tools or bool("".join(pending).strip())
                                elif pending and "".join(pending).strip():
                                    logger.info(f"dropped text written beside a lookup: {''.join(pending)[:160]!r}")
                                pending, message_calls_lookup = [], False
                            if node == "tools":
                                first_round = round_has_tool_call = False
                                answered_after_tools = False
                                rounds_done += 1
                        continue
                    msg, meta = data
                    if meta.get("langgraph_node") != "agent" or not isinstance(msg, AIMessage):
                        continue
                    if (text := msg.text) and not message_calls_lookup:
                        if lookup_possible and rounds_done < self._max_tool_rounds:
                            pending.append(text)
                        else:  # no lookup can follow this text: speak it as it arrives
                            await self._open_response()
                            await first_output()
                            await self.push_frame(LLMTextFrame(text))
                            spoke = True
                            answered_after_tools = answered_after_tools or bool(text.strip())
                    names = [c.get("name") for c in getattr(msg, "tool_call_chunks", None) or []] or \
                            [c["name"] for c in msg.tool_calls]
                    names = [n for n in names if n]
                    if not names:
                        continue
                    lookup = any(n not in SILENT_TOOLS for n in names)
                    message_calls_lookup = message_calls_lookup or lookup
                    lookup_tool_called = lookup_tool_called or lookup
                    silent_tool_called = silent_tool_called or any(n in SILENT_TOOLS for n in names)
                    if first_round and not spoke and lookup:
                        await first_output()
                        await self.push_frame(TTSSpeakFrame(self._fillers.next(language)))
                        spoke = True
                    if not round_has_tool_call:
                        round_has_tool_call = True
                        await self._close_response()  # the holding phrase goes to TTS now
            if not silent_tool_called and (not spoke or (lookup_tool_called and not answered_after_tools)):
                # The model ended the turn without a word (even after the graph's retries), which leaves the caller
                # in silence until they speak again: say something instead.
                logger.warning("turn ended with nothing said; speaking the fallback line")
                await self._open_response()
                await first_output()
                await self.push_frame(TTSSpeakFrame(phrase("repeat", language)))
        except asyncio.CancelledError:
            cancelled = True
            raise
        except Exception as e:  # noqa: BLE001 — surfaces as the pipeline's fallback line
            failed = True
            logger.error(f"LangGraph turn failed: {type(e).__name__}: {e}")
            if waiting_first_output:
                await first_output()
            await self.push_error(error_msg=f"LangGraph turn failed: {e}", exception=e)
        finally:
            if not cancelled:
                self.last_turn_failed = failed
            await self.stop_processing_metrics()
            if not cancelled or turn.end_on_cancel:
                await self._close_response()
            else:
                self._response_open = False  # interrupted: the aggregator already closed the turn
            if cancelled:
                if self._on_turn_cancelled is not None:
                    self._on_turn_cancelled()
            elif self._on_turn_done is not None:
                await self._on_turn_done()

    def _record_tools(self, turn: _Turn, node: str, update: Any) -> None:
        if not isinstance(update, dict):
            return
        for m in update.get("messages") or []:
            if node == "agent" and isinstance(m, AIMessage):
                for call in m.tool_calls:
                    turn.pending_calls[call["id"]] = call
            elif node == "tools" and isinstance(m, ToolMessage):
                call = turn.pending_calls.pop(m.tool_call_id, None) or {}
                name = m.name or call.get("name", "tool")
                # Failures aren't facts (a later turn may retry); call-control results aren't facts.
                if m.status == "error" or name in SILENT_TOOLS:
                    continue
                self.memory.record(name, call.get("args", {}), m.text.replace(FINAL_ROUND_NOTE, ""))
