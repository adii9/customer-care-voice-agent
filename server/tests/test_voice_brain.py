"""The voice path: the Pipecat brain wired to a CareConversation exactly as app/voice/pipeline.py wires it."""

from pipecat.frames.frames import LLMContextFrame, LLMTextFrame
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.tests.utils import run_test

from app.orchestration.brain import LangGraphBrain
from tests.fake_chat import tool_reply


def ctx(text):
    return LLMContextFrame(context=LLMContext(messages=[
        {"role": "user", "content": "(caller connected)"},
        {"role": "assistant", "content": "Hello, thank you for calling Volt Motors customer care."},
        {"role": "user", "content": text},
    ]))


def voice_brain(conv, done):
    async def on_turn_done():
        done.append(await conv.enforce())

    return LangGraphBrain(model=conv.deps.chat_model, system_prompt=conv.system_prompt, current_language=conv.language,
                          tools=conv.tools, memory=conv.memory, turn_notes=conv.notes_for_turn,
                          on_turn_done=on_turn_done, languages=conv.deps.languages,
                          default_language=conv.deps.default_language)


async def test_voice_turn_gets_policy_notes_and_enforces_handover(make_conv):
    conv = make_conv(["I'm so sorry. Let me look at your charger."], channel="browser")
    done = []
    down, _ = await run_test(voice_brain(conv, done), frames_to_send=[ctx("there is smoke coming out of my charger")])
    sent = "\n".join(m.text for m in conv.model.calls[0]["messages"])
    assert "[POLICY — safety]" in sent
    assert done and done[0] and "112" in done[0]  # the pipeline speaks this line and ends the call
    assert conv.session.escalation.priority == "urgent"


async def test_voice_turn_uses_care_tools(make_conv):
    conv = make_conv([tool_reply("find_customer", {"reference": "ORD-2041"}),
                      tool_reply("get_order_status", {"order_id": "ORD-2041"}),
                      "Thanks Priya, your car is due on the eighteenth of December."], channel="browser")
    done = []
    down, _ = await run_test(voice_brain(conv, done), frames_to_send=[ctx("where is my car, order 2041")])
    text = "".join(f.text for f in down if isinstance(f, LLMTextFrame))
    assert "eighteenth of December" in text
    assert conv.session.customer["id"] == "CUST-1001" and done == [None]
    assert any(f.tool == "get_order_status" for f in conv.memory.facts())
