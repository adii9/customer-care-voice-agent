"""Live checks against the real Claude API (skipped by default): `uv run pytest -m live`.
Needs ANTHROPIC_API_KEY in server/.env. Each test is one short conversation (a few cents)."""

import pytest

from app.care.analyst import claude_classifier
from app.care.conversation import CareConversation, CareDeps
from app.care.handover import claude_summarizer
from app.care.session import CareSession
from app.care.store import MemoryStore
from app.config import Settings
from app.orchestration.model import make_chat_model
from tests.conftest import make_systems

pytestmark = pytest.mark.live


@pytest.fixture
def live_conv():
    s = Settings()
    if not s.anthropic_api_key.get_secret_value():
        pytest.skip("ANTHROPIC_API_KEY not set")
    store = MemoryStore()
    deps = CareDeps(chat_model=make_chat_model(s, s.agent_model, max_tokens=400, timeout=30), store=store,
                    classify=claude_classifier(make_chat_model(s, s.analyst_model, max_tokens=300, streaming=False,
                                                               timeout=30)),
                    summarize=claude_summarizer(make_chat_model(s, s.summary_model, max_tokens=700, streaming=False,
                                                                timeout=30)),
                    systems=make_systems()[1])
    return CareConversation(CareSession(channel="text"), deps), store


async def test_live_delivery_delay(live_conv):
    conv, _ = live_conv
    await conv.text_turn("Hi, my new car was supposed to be delivered on the 20th of November and it still isn't here.")
    reply = await conv.text_turn("The order number is ORD-2041.")
    assert conv.session.customer and conv.session.customer["id"] == "CUST-1001"
    assert any(a["tool"] == "get_order_status" for a in conv.session.actions)
    assert "18" in reply or "eighteen" in reply.lower()
    assert conv.session.escalation is None


async def test_live_safety_escalates_with_summary(live_conv):
    conv, store = live_conv
    await conv.text_turn("My charger CHG-7702 is making a burning smell and sparking!")
    assert conv.session.escalation is not None and conv.session.escalation.priority == "urgent"
    await conv.control.handover_task
    h = store.handovers[conv.session.handover_id]
    assert h.summary_source == "llm" and h.suggested_next_action
