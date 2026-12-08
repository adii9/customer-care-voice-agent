---
applyTo: "server/tests/**,enterprise/tests/**"
---

- pytest with `asyncio_mode = auto`. Use the scripted model in `server/tests/fake_chat.py` and the in-process
  enterprise API from `conftest.py`; don't mock LangGraph or httpx internals.
- Name tests for the behaviour (`test_refund_is_advise_not_immediate`). One behaviour per test; parametrize phrases.
- Escalation rules: a phrase that must trigger and an everyday phrase that must not.
- No sleeps, no network, no real keys. Don't add to `test_live.py` unless asked.
