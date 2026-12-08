---
applyTo: "server/**/*.py,enterprise/**/*.py"
---

- Python 3.12, ruff with the config in the nearest `pyproject.toml` (line length 120, rules E, F, I, B, UP).
- Type hints on public functions.
- Async all the way in the voice path (`app/voice`, `app/orchestration`): never block the event loop.
- Enterprise calls go through `app/care/systems.py` (httpx, bearer token). Account resources sit under
  `/v1/customers/{customer_id}/...` in `enterprise/`, so ownership is enforced by the API, not trusted to the model.
- Log through the masking helpers in `app/observability/masking.py`.
- The system prompt is prompt-cached: keep `SYSTEM_PROMPT` stable and put per-turn facts on the caller message.
