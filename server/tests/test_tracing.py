"""LangSmith tracing: off without a key; with one, a call's turns, tools, escalation and handover land in one trace."""

import asyncio

from pipecat.tests.utils import run_test
from pydantic import SecretStr

from app.config import Settings
from app.observability.tracing import CallTrace, Tracer, make_tracer, mask_payload
from tests.fake_chat import tool_reply
from tests.test_voice_brain import ctx, voice_brain


class FakeLangSmith:
    """Stands in for langsmith.Client: keeps runs by id instead of sending them."""

    def __init__(self):
        self.runs: dict[str, dict] = {}

    def create_run(self, **run):
        rid = str(run.get("id"))
        self.runs[rid] = {**self.runs.get(rid, {}), **run}

    def update_run(self, run_id, **run):
        rid = str(run_id)
        self.runs[rid] = {**self.runs.get(rid, {}), **{k: v for k, v in run.items() if v is not None}}

    def by_name(self, name):
        return [r for r in self.runs.values() if r.get("name") == name]

    def parent_of(self, run):
        pid = run.get("parent_run_id")
        return self.runs.get(str(pid)) if pid else None


def traced_conv(make_conv, script, **kw):
    conv = make_conv(script, **kw)
    client = FakeLangSmith()
    conv.trace = Tracer(client, "test").call(conv.session.id, conv.session.channel)
    return conv, client


def test_tracing_is_off_without_a_key():
    assert make_tracer(Settings(_env_file=None, langsmith_api_key=SecretStr(""))) is None
    trace = CallTrace.off("s1", "browser")
    trace.start()
    with trace.context():
        trace.event("Escalation", {"reason": "x"})
    trace.end({"end_reason": "done"})
    assert not trace.enabled


def test_make_tracer_with_a_key_masks_pii(monkeypatch):
    made = {}
    monkeypatch.setattr("langsmith.Client", lambda **kw: made.update(kw) or "client")
    tracer = make_tracer(Settings(_env_file=None, langsmith_api_key=SecretStr("lsv2_test"), langsmith_project="p"))
    assert tracer is not None and tracer.project == "p" and tracer.client == "client"
    assert made["api_key"] == "lsv2_test" and made["hide_inputs"] is mask_payload and made["hide_outputs"] is mask_payload
    tracer = make_tracer(Settings(_env_file=None, langsmith_api_key=SecretStr("k"), langsmith_mask_pii=False))
    assert made["hide_inputs"] is None


def test_mask_payload_masks_nested_strings():
    out = mask_payload({"messages": [[{"content": [{"type": "text", "text": "call me on +91 98765 43210"}]}]],
                        "n": 3, "email": "a.b@example.com"})
    assert "43210" not in str(out) and "3210" in str(out) and out["email"] == "[email]" and out["n"] == 3


async def test_voice_call_is_one_trace_with_turn_tools_and_escalation(make_conv):
    conv, client = traced_conv(make_conv, [
        tool_reply("find_customer", {"reference": "ORD-2041"}),
        "I'm so sorry, Priya. Please step away from the charger.",
    ], channel="browser")
    conv.trace.start()
    done = []
    brain = voice_brain(conv, done)
    brain._langsmith = conv.trace.context  # as the pipeline wires it (tracing=conv.trace.context)
    await run_test(brain, frames_to_send=[ctx("there is smoke coming out of my charger, order 2041")])
    await asyncio.wait({conv.control.handover_task}, timeout=5)
    conv.trace.end({"end_reason": "escalated"})

    root = client.by_name("Voice call")[0]
    root_id = str(root["id"])
    assert root["outputs"]["end_reason"] == "escalated" and root["end_time"] is not None
    assert root["extra"]["metadata"]["thread_id"] == conv.session.id
    assert all(str(r["trace_id"]) == root_id for r in client.runs.values())  # one trace for the whole call

    turn = client.by_name("Turn 1")[0]
    assert str(turn["parent_run_id"]) == root_id
    tool = client.by_name("find_customer")[0]
    assert str(client.parent_of(tool)["name"]) == "tools" and str(client.parent_of(client.parent_of(tool))["id"]) == str(turn["id"])
    assert len(client.by_name("ScriptedChatModel")) == 2  # both Claude calls of the turn

    esc = client.by_name("Escalation")[0]
    assert str(esc["parent_run_id"]) == root_id and esc["inputs"]["requested_by"] == "policy"
    assert esc["outputs"]["handover_id"] == conv.session.handover_id


async def test_text_turns_are_traced_per_turn_with_the_session_as_thread(make_conv):
    conv, client = traced_conv(make_conv, ["Hello, how can I help?", "Sure."])
    await conv.text_turn("hi")
    await conv.text_turn("my email is jo@example.com")
    t1, t2 = client.by_name("Turn 1")[0], client.by_name("Turn 2")[0]
    assert t1.get("parent_run_id") is None and t2.get("parent_run_id") is None
    assert t1["trace_id"] != t2["trace_id"]
    assert t1["extra"]["metadata"]["thread_id"] == conv.session.id == t2["extra"]["metadata"]["thread_id"]
