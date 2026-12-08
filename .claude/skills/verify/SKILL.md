---
name: verify
description: Run the same checks CI runs (ruff, pytest, web build, terraform fmt) for the parts of the repo that changed, and summarise the result. Use before committing, before opening a PR, or when asked "do the tests pass?".
---

# Verify

1. Run `scripts/check.sh` from the repo root. Pass `--all` if the user asks for everything, or a base ref
   (`scripts/check.sh origin/main`) to compare against a specific branch.
2. If it passes, reply in one line with what ran and the test counts from the pytest lines.
3. If it fails:
   - Quote only the failing lines (test name and assertion, or ruff rule and file:line), not the whole log.
   - Re-run just what failed while fixing it (`cd server && uv run pytest -q tests/test_x.py -k name`,
     `uv run ruff check path`), not the whole suite each time.
   - When it's green, run `scripts/check.sh` once more to confirm, so the push hook finds a cached pass.
4. Never skip, delete or mark a test as expected-to-fail to get green. If a test looks wrong, say why and ask.

`pytest -m live` calls the real Claude API and needs a key: don't run it unless the user asks.
