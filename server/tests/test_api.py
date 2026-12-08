"""The HTTP API with a scripted model: text channel end to end, then the console sees the handover."""

import asyncio

import httpx
import pytest
from pydantic import SecretStr

from app.care.conversation import CareDeps
from app.care.store import MemoryStore
from app.config import Settings
from app.main import create_app
from tests.conftest import fixed_summary, make_systems
from tests.fake_chat import ScriptedChatModel, tool_reply


def make_app(scripts, *, token=""):
    store = MemoryStore()
    settings = Settings(_env_file=None, anthropic_api_key=SecretStr("x"), console_token=SecretStr(token),
                        static_dir="/nonexistent")

    _, systems = make_systems()

    def deps():
        return CareDeps(chat_model=ScriptedChatModel(script=scripts.pop(0)), store=store, summarize=fixed_summary,
                        systems=systems)

    return create_app(settings=settings, store=store, deps_factory=deps), store


@pytest.fixture
def client_for():
    def make(app):
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 5000)),
                                 base_url="http://test")
    return make


async def test_text_journey_to_handover_and_console(client_for):
    app, store = make_app([[
        tool_reply("find_customer", {"reference": "ORD-2041"}),
        tool_reply("get_order_status", {"order_id": "ORD-2041"}),
        "Your car is now due on the eighteenth of December. I'm sorry for the wait.",
        tool_reply("escalate_to_human", {"reason": "Wants compensation for delay", "priority": "high"},
                   text="Compensation is decided by a specialist; I'm connecting you now."),
    ]])
    async with client_for(app) as c:
        start = (await c.post("/api/text/sessions")).json()
        assert "BMW" in start["reply"]
        sid = start["session_id"]
        r1 = (await c.post(f"/api/text/sessions/{sid}/turns", json={"text": "Where is my car? Order 2041"})).json()
        assert r1["case"]["customer"]["name"] == "Julia Becker" and not r1["ended"]
        r2 = (await c.post(f"/api/text/sessions/{sid}/turns", json={"text": "I want compensation"})).json()
        assert r2["ended"] and r2["handover_id"]
        await asyncio.sleep(0)
        handovers = (await c.get("/api/console/handovers")).json()
        assert handovers[0]["id"] == r2["handover_id"] and handovers[0]["priority"] == "high"
        assert handovers[0]["category"] == "delivery_delay"  # inferred from the lookups (no analyst in this test)
        claimed = (await c.post(f"/api/console/handovers/{r2['handover_id']}/claim", json={"agent": "Meera"})).json()
        assert claimed["status"] == "claimed" and claimed["claimed_by"] == "Meera"
        assert (await c.post(f"/api/text/sessions/{sid}/turns", json={"text": "hello?"})).status_code == 404


async def test_console_requires_token_when_set(client_for):
    app, _ = make_app([], token="s3cret")
    async with client_for(app) as c:
        assert (await c.get("/api/console/handovers")).status_code == 401
        ok = await c.get("/api/console/handovers", headers={"Authorization": "Bearer s3cret"})
        assert ok.status_code == 200


async def test_console_is_local_only_without_token():
    app, _ = make_app([])
    transport = httpx.ASGITransport(app=app, client=("203.0.113.9", 5000))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        assert (await c.get("/api/console/handovers")).status_code == 401


async def test_text_input_is_bounded(client_for):
    app, _ = make_app([["Hi"]])
    async with client_for(app) as c:
        sid = (await c.post("/api/text/sessions")).json()["session_id"]
        r = await c.post(f"/api/text/sessions/{sid}/turns", json={"text": "x" * 5000})
        assert r.status_code == 422


async def test_model_failure_hands_over(client_for):
    app, store = make_app([[RuntimeError("API down")]])
    async with client_for(app) as c:
        sid = (await c.post("/api/text/sessions")).json()["session_id"]
        r = (await c.post(f"/api/text/sessions/{sid}/turns", json={"text": "My charger is broken"})).json()
        assert r["ended"] and "specialist" in r["reply"]
        assert r["case"]["escalation"]["requested_by"] == "fallback"


async def test_health(client_for):
    app, _ = make_app([])
    async with client_for(app) as c:
        assert (await c.get("/api/health")).json()["ok"] is True


async def test_aws_store_writes_dynamodb_and_sqs():
    from app.care.handover import Handover
    from app.care.store import AwsStore

    calls = []

    class Fake:
        def __init__(self, svc):
            self.svc = svc

        def put_item(self, **kw):
            calls.append(("ddb", kw))

        def send_message(self, **kw):
            calls.append(("sqs", kw))

    store = AwsStore(table="t", queue_url="https://sqs/q", region="ap-south-1", client_factory=Fake)
    await store.save_case({"id": "abc"})
    h = Handover(id="HO-1", session_id="abc", created_at="2026-12-08T00:00:00+00:00", priority="high", reason="r",
                 triggers=[], requested_by="agent", channel="text", customer=None, verified=False, category="other",
                 sentiment=0, frustration="low", confidence=1, issue_summary="", customer_wants="",
                 suggested_next_action="", open_questions=[], actions_taken=[], commitments=[], transcript=[],
                 summary_source="rules")
    await store.save_handover(h)
    await store.claim_handover("HO-1", "Meera")
    kinds = [k for k, _ in calls]
    assert kinds == ["ddb", "ddb", "sqs", "ddb"]  # the claim updates DynamoDB but isn't re-queued
    assert all("expires_at" in kw["Item"] for k, kw in calls if k == "ddb")


async def test_ice_patch_passes_candidate_objects(client_for):
    app, _ = make_app([])
    seen = []

    class Handler:
        async def handle_patch_request(self, req):
            seen.append(req)

    app.state.webrtc_handler = Handler()
    app.state.active_pcs = {"pc-1"}
    cand = {"candidate": "candidate:1 1 udp 2122260223 192.168.1.2 54321 typ host", "sdp_mid": "0",
            "sdp_mline_index": 0}
    async with client_for(app) as c:
        ok = await c.patch("/api/calls/offer", json={"pc_id": "pc-1", "candidates": [cand]})
        assert ok.status_code == 200
        assert seen[0].candidates[0].candidate == cand["candidate"] and seen[0].candidates[0].sdp_mline_index == 0
        assert (await c.patch("/api/calls/offer", json={"candidates": []})).status_code == 400
        assert (await c.patch("/api/calls/offer", json={"pc_id": "pc-1", "candidates": [{"x": 1}]})).status_code == 400
        assert (await c.patch("/api/calls/offer", json={"pc_id": "nope", "candidates": []})).status_code == 404
