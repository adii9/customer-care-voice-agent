"""The agent ↔ tools loop for one caller turn: START → agent → (tools → agent)* → END.

Stateless per turn: the input is the system prompt plus the conversation as actually spoken; nothing
is checkpointed. Latency rules:
- the agent node streams (callers use `astream(..., stream_mode="messages")`);
- all tool calls of a round run in parallel, under one time budget shared by the whole turn;
- after `max_tool_rounds` the model must answer: tools stay bound (the history holds tool_use blocks,
  which Anthropic only accepts alongside tool definitions) but with tool_choice "none", and any tool
  call it still emits is ignored.
"""

import asyncio
import time
from typing import Annotated, Any, TypedDict

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage, ToolMessage
from langchain_core.runnables import Runnable, RunnableConfig
from langchain_core.tools import BaseTool
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from loguru import logger

from app.orchestration.limits import MAX_TOOL_OUTPUT_CHARS, TURN_TOOL_BUDGET_S, to_text, truncate

FINAL_ROUND_NOTE = "\n(No more lookups this turn: answer the caller now with what you have.)"


EMPTY_REPLY_RETRIES = 2
# Tools that end or steer the call (hang up, hand over to a person) rather than look something up.
CALL_CONTROL_TOOLS = frozenset({"end_call", "escalate_to_human"})


def _is_empty(reply: Any, *, tools_allowed: bool = True) -> bool:
    """No words, and no tool call that will run. In the final round tool calls are ignored, so one is not a reply."""
    return isinstance(reply, AIMessage) and not reply.text.strip() and not (tools_allowed and reply.tool_calls)


def timed_out_text(name: str) -> str:
    return (f"The {name} lookup timed out. Tell the caller honestly that you couldn't get that information "
            "right now and offer a callback.")


class TurnState(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]
    tool_rounds: int
    tool_seconds: float


def _final_model(model: BaseChatModel, tools: list[BaseTool]) -> Runnable:
    if not tools:
        return model
    try:
        return model.bind_tools(tools, tool_choice={"type": "none"})
    except (NotImplementedError, ValueError, TypeError) as e:
        # An unbound model would be rejected by Anthropic (history has tool_use blocks), and a model
        # that can still call tools would break the round cap: fail at build time instead.
        raise ValueError(f"model must support tool_choice 'none' for the final tool round: {e}") from e


def _message(call: dict, content: str, status: str) -> ToolMessage:
    return ToolMessage(content=content, tool_call_id=call["id"], name=call["name"], status=status)


async def _run_one(tool: BaseTool | None, call: dict, config: RunnableConfig) -> ToolMessage:
    if tool is None:
        return _message(call, f"Tool error: no tool named {call['name']}.", "error")
    try:
        # Invoked with the ToolCall, the tool reports its own status (ToolException → "error").
        result = await tool.ainvoke({**call, "type": "tool_call"}, config)
    except asyncio.CancelledError:
        raise
    except Exception as e:  # noqa: BLE001 — tools report errors as ToolException; this guards anything else
        logger.warning(f"tool {call['name']} raised {type(e).__name__}: {e}")
        return _message(call, f"Tool error: {str(e).strip() or type(e).__name__}", "error")
    if isinstance(result, ToolMessage):
        return _message(call, truncate(to_text(result.content), MAX_TOOL_OUTPUT_CHARS), result.status)
    return _message(call, truncate(to_text(result), MAX_TOOL_OUTPUT_CHARS), "success")


async def run_tool_calls(calls: list[dict], tools: dict[str, BaseTool], *, budget_s: float,
                         config: RunnableConfig) -> list[ToolMessage]:
    """Run every call concurrently; calls still running when the budget is spent are cancelled."""
    tasks = [asyncio.create_task(_run_one(tools.get(c["name"]), c, config)) for c in calls]
    try:
        if budget_s > 0:
            await asyncio.wait(tasks, timeout=budget_s)
    finally:
        for t in tasks:
            if not t.done():
                t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)  # let cancelled tools unwind
    return [_message(call, timed_out_text(call["name"]), "error") if task.cancelled() else task.result()
            for call, task in zip(calls, tasks, strict=True)]


def build_graph(model: BaseChatModel, tools: list[BaseTool], *, max_tool_rounds: int = 3,
                tool_budget_s: float = TURN_TOOL_BUDGET_S):
    by_name = {t.name: t for t in tools}
    bound = model.bind_tools(tools) if tools else model
    final = _final_model(model, tools)

    def rounds_left(state: TurnState) -> bool:
        return bool(tools) and state.get("tool_rounds", 0) < max_tool_rounds

    async def agent(state: TurnState, config: RunnableConfig) -> dict[str, Any]:
        tools_allowed = rounds_left(state)
        llm = bound if tools_allowed else final
        for attempt in range(EMPTY_REPLY_RETRIES + 1):
            reply = await llm.ainvoke(state["messages"], config)
            if not _is_empty(reply, tools_allowed=tools_allowed):
                break
            # Claude sometimes ends a turn with no text and no tool call (seen on about one live reply in ten): the
            # caller would sit in silence until they spoke again. The same request almost always answers on a retry.
            logger.warning(f"model returned an empty reply (attempt {attempt + 1}); "
                           f"{'retrying' if attempt < EMPTY_REPLY_RETRIES else 'giving up'}")
        return {"messages": [reply]}

    def route(state: TurnState) -> str:
        last = state["messages"][-1]
        if isinstance(last, AIMessage) and last.tool_calls and rounds_left(state):
            return "tools"
        return END

    async def run_tools(state: TurnState, config: RunnableConfig) -> dict[str, Any]:
        used = state.get("tool_seconds", 0.0)
        rounds = state.get("tool_rounds", 0) + 1
        t0 = time.monotonic()
        results = await run_tool_calls(state["messages"][-1].tool_calls, by_name,
                                       budget_s=tool_budget_s - used, config=config)
        if rounds >= max_tool_rounds and results:
            results[-1].content += FINAL_ROUND_NOTE
        return {"messages": results, "tool_rounds": rounds, "tool_seconds": used + time.monotonic() - t0}

    graph = StateGraph(TurnState)
    graph.add_node("agent", agent)
    graph.add_node("tools", run_tools)
    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", route, ["tools", END])
    def after_tools(state: TurnState) -> str:
        """Back to the model, unless the round only hung up or transferred and the model already said its line with
        that call: asking again made it say goodbye twice ("…have a good day. Thanks again, have a good day!")."""
        call = next((m for m in reversed(state["messages"]) if isinstance(m, AIMessage)), None)
        if call is not None and call.tool_calls and call.text.strip() \
                and all(c["name"] in CALL_CONTROL_TOOLS for c in call.tool_calls):
            return END
        return "agent"

    graph.add_conditional_edges("tools", after_tools, ["agent", END])
    return graph.compile()
