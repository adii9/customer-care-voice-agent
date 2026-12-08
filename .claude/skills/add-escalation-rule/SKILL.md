---
name: add-escalation-rule
description: Add or change a deterministic escalation trigger (safety, legal, human, compensation, injection, sensitive data) in the voice agent's guard, with tests for both the hit and the false alarm. Use when a phrase should (or shouldn't) hand the caller to a human.
---

# Add an escalation rule

The guard in `server/app/care/policy.py` runs on every caller turn *before* the model, so a bad pattern either misses
a dangerous call or hands routine calls to humans. Both have happened in this repo ("the app crashed" was once an
urgent safety handover; "my battery is swelling" once triggered nothing), so every change needs both kinds of test.

1. **Write the tests first** in `server/tests/test_policy.py`:
   - add the new phrase to the parametrized list of the trigger kind it belongs to (`test_safety_is_immediate_and_urgent`,
     `test_legal`, `test_human_request`, ...), and
   - add at least one everyday phrase with the same keyword that must *not* trigger to
     `test_ordinary_complaints_do_not_trigger`.
   Run `cd server && uv run pytest -q tests/test_policy.py` and see the new case fail.
2. **Change the pattern** in the matching list (`SAFETY`, `LEGAL`, `HUMAN`, `COMPENSATION`, `INJECTION`, `OTP`...).
   Anchor ambiguous words to phrases (`(?:car|vehicle) crashed`, not `crash`). Add the German form if callers would
   say it. Keep the module docstring's table in step if a new kind or level appears.
3. **Run** `uv run pytest -q tests/test_policy.py tests/test_journeys.py` until green, then `scripts/check.sh`.
4. **Review**: hand the diff to the `conversation-reviewer` subagent (does the handover still sound right?) and the
   `security-reviewer` (can it be bypassed?). Run them in parallel.
5. Report the phrases now caught, the phrases deliberately not caught, and the test names.

Levels: `immediate` hands over this turn; `advise` adds a policy note and the model hands over after acknowledging;
`note` only guides the reply. Priority `urgent` is for danger to people.
