---
agent: agent
description: Run the CI checks for what changed and summarise the result
---

Run `scripts/check.sh` from the repo root (add `--all` if I asked for everything). If it passes, give one line with
what ran and the test counts. If it fails, quote only the failing test or lint lines, fix them while re-running only
what failed, then run `scripts/check.sh` once more. Never skip or delete a test to get green. Don't run
`pytest -m live`.
