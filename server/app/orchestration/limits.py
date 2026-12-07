"""Tool-call limits shared by the graph and the brain, and helpers that turn tool output into model text."""

from typing import Any

TURN_TOOL_BUDGET_S = 4.0  # all tool calls of one caller turn share this budget
MAX_TOOL_OUTPUT_CHARS = 4000  # every tool result is cut to this before the model sees it
TRUNCATED = "\n…[output truncated]"


def to_text(value: Any) -> str:
    """Tool output (str, content blocks, dicts…) as plain text for the model."""
    if isinstance(value, str):
        return value
    if isinstance(value, tuple) and len(value) == 2:  # (content, artifact)
        return to_text(value[0])
    if isinstance(value, list):
        parts = []
        for item in value:
            if isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text", "")))
            else:
                parts.append(to_text(item))
        return "\n".join(p for p in parts if p)
    return str(value)


def truncate(text: str, max_chars: int) -> str:
    return text if len(text) <= max_chars else text[:max_chars] + TRUNCATED
