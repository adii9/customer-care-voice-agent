"""The streaming Claude chat model the brain runs on, and the no-thinking setting every quick call shares."""

from typing import Any

from langchain_anthropic import ChatAnthropic

from app.config import Settings


def no_thinking(model: str) -> dict[str, Any]:
    """ChatAnthropic kwargs that turn extended thinking off for `model`.

    Haiku 5.5 and Sonnet 5.5 think by default, and thinking tokens count against max_tokens. On a voice turn capped
    at 400 tokens the hidden thinking used the whole budget about one turn in three: the reply came back empty (the
    caller sat in silence until they spoke again) or cut off mid-word. Measured on the turn that went silent in calls
    10 and 11 (scripts/thinking_sweep.py): thinking on, 5 of 16 empty, 2.4 s median; thinking off, 0 of 16, 0.8 s.
    The parameter differs per model: Haiku 5.5 takes "disabled" (at effort high or below; its default is medium),
    Sonnet 5.5 rejects "disabled" with a 400 and takes "between_tools" instead. Other models keep their default.
    """
    if model.startswith("claude-sonnet-5-5"):
        return {"thinking": {"type": "between_tools"}}
    if model.startswith("claude-haiku-5"):
        return {"thinking": {"type": "disabled"}}
    return {}


def make_chat_model(settings: Settings, model: str, *, max_tokens: int = 400, streaming: bool = True,
                    timeout: float = 8) -> ChatAnthropic:
    # Bounded: one 8 s attempt, no SDK retries, so a stuck request reaches the fallback line quickly.
    return ChatAnthropic(model=model, api_key=settings.anthropic_api_key.get_secret_value(),
                         max_tokens=max_tokens, streaming=streaming, timeout=timeout, max_retries=0, **no_thinking(model))
