from app.config import Settings
from app.orchestration.model import make_chat_model


def test_chat_model_is_bounded_and_streaming():
    model = make_chat_model(Settings(_env_file=None, anthropic_api_key="sk-ant-test"), "claude-haiku-5-5")
    assert model.model == "claude-haiku-5-5"
    assert model.max_tokens == 400 and model.streaming is True
    assert model.default_request_timeout == 8 and model.max_retries == 0
    assert model.anthropic_api_key.get_secret_value() == "sk-ant-test"


def test_system_cache_breakpoint_reaches_the_request():
    from langchain_core.messages import HumanMessage, SystemMessage

    model = make_chat_model(Settings(_env_file=None, anthropic_api_key="sk-ant-test"), "claude-haiku-5-5")
    system = SystemMessage(content=[{"type": "text", "text": "Prompt", "cache_control": {"type": "ephemeral"}},
                                    {"type": "text", "text": "Facts"}])
    payload = model._get_request_payload([system, HumanMessage("hi")])
    assert payload["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert "cache_control" not in payload["system"][1]


def test_final_round_binding_sends_tool_choice_none():
    from langchain_core.messages import HumanMessage
    from langchain_core.tools import StructuredTool

    from app.orchestration.graph import _final_model

    def lookup(q: str) -> str:
        """Look up."""
        return q

    model = make_chat_model(Settings(_env_file=None, anthropic_api_key="sk-ant-test"), "claude-haiku-5-5")
    bound = _final_model(model, [StructuredTool.from_function(lookup)])
    payload = bound.bound._get_request_payload([HumanMessage("hi")], **bound.kwargs)
    assert payload["tool_choice"] == {"type": "none"} and payload["tools"][0]["name"] == "lookup"


def test_brain_messages_keep_both_cache_breakpoints_in_the_anthropic_request():
    from langchain_core.messages import AIMessage, HumanMessage

    from app.orchestration.brain import LangGraphBrain

    model = make_chat_model(Settings(_env_file=None, anthropic_api_key="sk-ant-test"), "claude-haiku-5-5")
    brain = LangGraphBrain(model=model, system_prompt="Prompt", current_language=lambda: "en")
    brain.memory.record("orders", {"id": "1"}, "delayed")
    messages = brain.build_messages([], [HumanMessage("(caller connected)"), AIMessage("Hi!"), HumanMessage("And?")])
    payload = model._get_request_payload(messages)
    assert payload["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert payload["messages"][1] == {"role": "assistant", "content": [
        {"type": "text", "text": "Hi!", "cache_control": {"type": "ephemeral"}}]}
    last = payload["messages"][2]["content"]
    assert last[0]["text"].startswith("<tool_facts>") and last[1] == {"type": "text", "text": "And?"}
