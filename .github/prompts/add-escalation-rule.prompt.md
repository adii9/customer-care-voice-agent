---
agent: agent
description: Add or change an escalation trigger with tests for the hit and the false alarm
argument-hint: The phrase and what should happen, e.g. "my charging cable is melting → urgent safety handover"
---

Change the escalation guard in `server/app/care/policy.py` for: ${input:rule:phrase and expected behaviour}

1. First add tests in `server/tests/test_policy.py`: the phrase in the parametrized list for its trigger kind, and at
   least one everyday phrase with the same keyword in `test_ordinary_complaints_do_not_trigger`. Run them and see the
   new case fail.
2. Change the matching pattern (`SAFETY`, `LEGAL`, `HUMAN`, `COMPENSATION`, ...). Anchor ambiguous words to phrases;
   add the German form where callers would use it.
3. Run `cd server && uv run pytest -q tests/test_policy.py tests/test_journeys.py`, then `scripts/check.sh`.
4. Report what is now caught, what is deliberately not, and the test names. Then hand off to `security-reviewer`.
