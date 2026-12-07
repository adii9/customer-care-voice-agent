"""A scripted chat model for orchestration tests: no network, deterministic, streams like Claude.

    model = ScriptedChatModel(script=[
        tool_reply("get_order", {"order_id": "1002"}),   # round 1: a tool call
        "Your order is delayed until Friday.",            # round 2: streamed text
    ])

Each model call pops the next scripted reply. Text is streamed word by word; tool calls stream as
tool_call_chunks after any text. `calls` records the messages and bind kwargs of every request.
"""

import asyncio
import json
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from typing import Any

from langchain_core.callbacks import AsyncCallbackManagerForLLMRun, CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from langchain_core.tools import BaseTool
from pydantic import ConfigDict, Field

Reply = str | AIMessage | Exception | Callable[[list[BaseMessage]], "Reply"]


def tool_reply(name: str, args: dict, *, text: str = "", call_id: str | None = None,
               more: Sequence[tuple[str, dict]] = ()) -> AIMessage:
    calls = [{"name": name, "args": args, "id": call_id or f"call_{name}", "type": "tool_call"}]
    calls += [{"name": n, "args": a, "id": f"call_{n}_{i}", "type": "tool_call"} for i, (n, a) in enumerate(more)]
    return AIMessage(content=text, tool_calls=calls)


class ScriptedChatModel(BaseChatModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    script: list[Any] = Field(default_factory=list)
    chunk_delay_s: float = 0.0
    first_chunk_delay_s: float = 0.0
    calls: list[dict] = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "scripted-fake"

    def bind_tools(self, tools: Sequence[BaseTool], **kwargs):
        return self.bind(tools=[t["name"] if isinstance(t, dict) else getattr(t, "name", None) or t.__name__ for t in tools],
                         **kwargs)

    def _next(self, messages: list[BaseMessage], kwargs: dict) -> AIMessage:
        self.calls.append({"messages": list(messages), "kwargs": dict(kwargs)})
        if not self.script:
            raise AssertionError("ScriptedChatModel ran out of replies")
        reply = self.script.pop(0)
        while callable(reply) and not isinstance(reply, AIMessage):
            reply = reply(messages)
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, AIMessage) else AIMessage(content=reply)

    def _generate(self, messages: list[BaseMessage], stop: list[str] | None = None,
                  run_manager: CallbackManagerForLLMRun | None = None, **kwargs) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=self._next(messages, kwargs))])

    def _stream(self, messages, stop=None, run_manager=None, **kwargs) -> Iterator[ChatGenerationChunk]:
        raise NotImplementedError("use the async API")

    async def _astream(self, messages: list[BaseMessage], stop: list[str] | None = None,
                       run_manager: AsyncCallbackManagerForLLMRun | None = None,
                       **kwargs) -> AsyncIterator[ChatGenerationChunk]:
        reply = self._next(messages, kwargs)
        first = True

        async def pause():
            nonlocal first
            delay = self.first_chunk_delay_s if first else self.chunk_delay_s
            first = False
            if delay:
                await asyncio.sleep(delay)

        text = reply.content if isinstance(reply.content, str) else reply.text
        words = text.split(" ") if text else []
        if not words and not reply.tool_calls:  # Claude can end a turn with an empty message: one empty chunk
            yield ChatGenerationChunk(message=AIMessageChunk(content=""))
        for i, word in enumerate(words):
            await pause()
            yield ChatGenerationChunk(message=AIMessageChunk(content=word if i == 0 else " " + word))
        for i, call in enumerate(reply.tool_calls):
            await pause()
            yield ChatGenerationChunk(message=AIMessageChunk(content="", tool_call_chunks=[{
                "name": call["name"], "args": json.dumps(call["args"]), "id": call["id"], "index": i,
                "type": "tool_call_chunk"}]))
        if reply.usage_metadata:  # token usage arrives with the last chunk, as with Claude
            yield ChatGenerationChunk(message=AIMessageChunk(content="", usage_metadata=reply.usage_metadata))
