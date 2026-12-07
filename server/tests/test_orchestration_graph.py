import asyncio
import time

import pytest
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import StructuredTool

from app.orchestration.graph import build_graph
from tests.fake_chat import ScriptedChatModel, tool_reply


def make_tool(name: str, result: str = "ok", *, sleep: float = 0.0, log: list | None = None):
    async def run(order_id: str = "") -> str:
        if log is not None:
            log.append(("start", name, time.monotonic()))
        try:
            await asyncio.sleep(sleep)
        except asyncio.CancelledError:
            if log is not None:
                log.append(("cancelled", name, time.monotonic()))
            raise
        return f"{result} {order_id}".strip()

    return StructuredTool.from_function(coroutine=run, name=name, description=f"{name} tool")


def start(text="Where is order 1002?"):
    return {"messages": [SystemMessage("You are Priya."), HumanMessage(text)]}


async def test_plain_answer_without_tools():
    model = ScriptedChatModel(script=["Hello there."])
    out = await build_graph(model, []).ainvoke(start("hi"))
    assert out["messages"][-1].content == "Hello there."
    assert "tools" not in model.calls[0]["kwargs"]  # no tools → model isn't bound


async def test_tool_round_then_answer():
    model = ScriptedChatModel(script=[tool_reply("orders", {"order_id": "1002"}), "It is delayed."])
    out = await build_graph(model, [make_tool("orders", "delayed")]).ainvoke(start())
    tool_msgs = [m for m in out["messages"] if isinstance(m, ToolMessage)]
    assert [m.content for m in tool_msgs] == ["delayed 1002"]
    assert tool_msgs[0].tool_call_id == "call_orders"
    assert out["messages"][-1].content == "It is delayed."
    assert model.calls[0]["kwargs"]["tools"] == ["orders"]
    # The second request carries the tool result.
    assert isinstance(model.calls[1]["messages"][-1], ToolMessage)


async def test_tool_calls_of_a_round_run_in_parallel():
    log = []
    tools = [make_tool("a", sleep=0.2, log=log), make_tool("b", sleep=0.2, log=log)]
    model = ScriptedChatModel(script=[tool_reply("a", {}, more=[("b", {})]), "Done."])
    t0 = time.monotonic()
    out = await build_graph(model, tools).ainvoke(start())
    assert time.monotonic() - t0 < 0.35  # sequential would take 0.4 s
    assert sorted(m.name for m in out["messages"] if isinstance(m, ToolMessage)) == ["a", "b"]


async def test_slow_tool_hits_budget_and_agent_is_told():
    log = []
    tools = [make_tool("fast", "fine"), make_tool("slow", sleep=5, log=log)]
    model = ScriptedChatModel(script=[tool_reply("fast", {}, more=[("slow", {})]), "Sorry, I couldn't check."])
    t0 = time.monotonic()
    out = await build_graph(model, tools, tool_budget_s=0.1).ainvoke(start())
    assert time.monotonic() - t0 < 1.0
    results = {m.name: m.content for m in out["messages"] if isinstance(m, ToolMessage)}
    assert results["fast"] == "fine"
    assert "timed out" in results["slow"] and "callback" in results["slow"]
    assert any(kind == "cancelled" for kind, *_ in log)  # the slow call was stopped, not abandoned


async def test_tool_rounds_are_capped():
    tools = [make_tool("orders")]
    model = ScriptedChatModel(script=[tool_reply("orders", {}, call_id="c1"), tool_reply("orders", {}, call_id="c2"),
                                      tool_reply("orders", {}, call_id="c3", text="Here is what I found.")])
    out = await build_graph(model, tools, max_tool_rounds=2).ainvoke(start())
    assert len([m for m in out["messages"] if isinstance(m, ToolMessage)]) == 2
    assert len(model.calls) == 3
    final = model.calls[2]
    assert final["kwargs"].get("tool_choice") == {"type": "none"}  # tools stay bound (history has tool_use)
    assert "answer the caller now" in final["messages"][-1].content
    assert out["messages"][-1].text == "Here is what I found."


async def test_unknown_tool_and_raising_tool_become_tool_messages():
    async def boom() -> str:
        raise RuntimeError("db down")

    tools = [StructuredTool.from_function(coroutine=boom, name="boom", description="explodes")]
    model = ScriptedChatModel(script=[tool_reply("boom", {}, more=[("ghost", {})]), "Sorry."])
    out = await build_graph(model, tools).ainvoke(start())
    results = {m.name: m.content for m in out["messages"] if isinstance(m, ToolMessage)}
    assert results["boom"].startswith("Tool error: db down")
    assert "no tool named ghost" in results["ghost"]


async def test_cancelling_the_run_cancels_running_tools():
    log = []
    model = ScriptedChatModel(script=[tool_reply("slow", {}), "never"])
    graph = build_graph(model, [make_tool("slow", sleep=5, log=log)], tool_budget_s=10)
    task = asyncio.create_task(graph.ainvoke(start()))
    for _ in range(100):
        await asyncio.sleep(0.01)
        if log:
            break
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0.01)
    assert [kind for kind, *_ in log] == ["start", "cancelled"]


async def test_streams_agent_text_chunks():
    model = ScriptedChatModel(script=["One two three."])
    chunks = []
    async for chunk, meta in build_graph(model, []).astream(start("hi"), stream_mode="messages"):
        if meta.get("langgraph_node") == "agent" and chunk.text:
            chunks.append(chunk.text)
    assert chunks == ["One", " two", " three."]



def test_final_round_requires_tool_choice_none_support():
    from app.orchestration.graph import _final_model

    class NoNone(ScriptedChatModel):
        def bind_tools(self, tools, **kwargs):
            if "tool_choice" in kwargs:
                raise NotImplementedError("no tool_choice")
            return super().bind_tools(tools, **kwargs)

    with pytest.raises(ValueError, match="tool_choice"):
        _final_model(NoNone(), [make_tool("orders")])


async def test_a_final_round_that_only_tries_a_tool_is_retried_for_words():
    """Seen live: after the last tool round the model emitted a (ignored) tool call and no text: silence."""
    from langchain_core.tools import StructuredTool

    from app.orchestration.graph import build_graph
    from tests.fake_chat import ScriptedChatModel, tool_reply

    async def lookup() -> str:
        return "ok"

    tool = StructuredTool.from_function(coroutine=lookup, name="lookup", description="x")
    model = ScriptedChatModel(script=[tool_reply("lookup", {}), tool_reply("lookup", {}), tool_reply("lookup", {}),
                                      "Here is the answer."])
    out = await build_graph(model, [tool], max_tool_rounds=2).ainvoke({"messages": [("user", "hi")]})
    assert out["messages"][-1].text == "Here is the answer."


# --- call control: no second goodbye (seen live: "…आपका दिन अच्छा रहे। धन्यवाद, आपका दिन अच्छा रहे। बाय!") -------------

async def test_a_goodbye_written_with_end_call_is_not_followed_by_another_one():
    model = ScriptedChatModel(script=[tool_reply("end_call", {}, text="Thanks, have a good day!"), "Thanks again, bye!"])
    out = await build_graph(model, [make_tool("end_call", "hanging up")]).ainvoke(start("No thanks."))
    assert len(model.calls) == 1  # the model isn't asked for another reply after hanging up
    assert isinstance(out["messages"][-1], ToolMessage)  # the tool still ran
    spoken = [m.text for m in out["messages"] if getattr(m, "type", "") == "ai"]
    assert spoken == ["Thanks, have a good day!"]


async def test_the_same_holds_for_a_transfer():
    model = ScriptedChatModel(script=[tool_reply("escalate_to_human", {}, text="Connecting you now."), "Connecting you!"])
    await build_graph(model, [make_tool("escalate_to_human")]).ainvoke(start("I want a person."))
    assert len(model.calls) == 1


async def test_end_call_without_a_goodbye_still_gets_one():
    model = ScriptedChatModel(script=[tool_reply("end_call", {}), "Thanks for calling, bye!"])
    out = await build_graph(model, [make_tool("end_call")]).ainvoke(start("Bye."))
    assert len(model.calls) == 2 and out["messages"][-1].content == "Thanks for calling, bye!"


async def test_a_lookup_next_to_end_call_still_gets_its_answer():
    model = ScriptedChatModel(script=[tool_reply("orders", {"order_id": "1"}, text="Let me check.", more=[("end_call", {})]),
                                      "It's delayed. Bye!"])
    out = await build_graph(model, [make_tool("orders", "delayed"), make_tool("end_call")]).ainvoke(start())
    assert len(model.calls) == 2 and out["messages"][-1].content == "It's delayed. Bye!"
