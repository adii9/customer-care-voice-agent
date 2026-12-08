# CLAUDE.md

Guidance for Claude Code in this repository. The VS Code Copilot equivalent is `.github/copilot-instructions.md`;
keep the two in step.

## What this is

A first-contact voice agent ("Lena") for BMW Customer Care in Germany (unofficial concept demo). A caller talks in the
browser; the agent works out the complaint, looks things up in mock enterprise systems, takes safe actions, and hands
over to a human with a summary when it shouldn't continue alone.

| Part | Where | Stack |
|---|---|---|
| Voice agent | `server/` | Python 3.12, FastAPI, Pipecat (WebRTC, VAD, STT/TTS), LangGraph tool loop, Claude |
| Escalation guard | `server/app/care/policy.py` | Deterministic rules run on every caller turn, before the model |
| System prompt | `server/app/care/prompt.py` | Stable text only (prompt-cached); per-turn notes go on the caller message |
| Mock enterprise APIs | `enterprise/` | FastAPI service in its own container (CRM, orders, Wallbox, warranty) |
| Caller page + agent console | `web/` | Vite, TypeScript, Three.js |
| Target infrastructure | `infra/terraform/` | AWS `eu-central-1` (never applied from here) |

## Commands

```bash
cd server && uv sync && uv run pytest -q && uv run ruff check .      # agent: tests use a scripted model, no network
cd enterprise && uv run pytest -q && uv run ruff check .             # enterprise API
cd web && npm ci && npm run build                                    # type-check + build
scripts/check.sh            # all of the above, only for the parts you changed (what pre-push and the hooks run)
uv run pytest -m live       # real Claude calls; needs ANTHROPIC_API_KEY in server/.env; a person runs these
docker compose up --build   # whole stack; caller page on :8000, console on :8000/console
```

## Rules

- **Never read, print or commit secrets.** Keys live in `server/.env` (git-ignored). Use `server/.env.example` for
  names. The hooks block `.env` access and scan every commit.
- **Escalation is safety-critical.** Any change to `policy.py` needs a test that it fires on the new phrase *and* a test
  that an ordinary complaint still doesn't (see the false-alarm list in `tests/test_policy.py`). Use the
  `add-escalation-rule` skill.
- **The agent never promises money**, never confirms facts a tool didn't return, and apologises at most once per call.
  Prompt changes go past the `conversation-reviewer` subagent.
- **Mask personal data** in logs and traces through `app/observability/masking.py`; don't log raw transcripts.
- Python: ruff config in each `pyproject.toml` (line length 120). Type hints on public functions. Tests live in each
  package's `tests/`, named for behaviour (`test_refund_is_advise_not_immediate`).
- Don't touch `docs/architecture/` or `docs/design.md` unless asked; they are maintained separately.

## How work is orchestrated here

The main conversation plans, delegates and integrates. Focused work goes to subagents in `.claude/agents/`, each with
its own context window and only the tools it needs, so file dumps and test logs stay out of the main thread and only
the conclusion comes back.

| Subagent | Use it for | Can edit? |
|---|---|---|
| `architect` | Design questions, trade-offs, interfaces, a short ADR before a non-trivial change | No (read + web) |
| `frontend` | Anything in `web/`: caller page, console, Three.js orb | `web/` only |
| `test-writer` | Tests for a change, or reproducing a bug as a failing test first | `server/tests/`, `enterprise/tests/` |
| `security-reviewer` | Review a diff for secrets, PII leaks, guard bypasses, unsafe tool actions | No |
| `conversation-reviewer` | Review prompt / policy changes against how a real care agent should sound | No |

Typical flow for a feature: `architect` (plan) → main thread or `frontend` (build) → `test-writer` (tests) →
`security-reviewer` and, for prompt or policy changes, `conversation-reviewer` (review) → person approves the PR.
Run independent subagents in parallel (for example the two reviewers).

Skills in `.claude/skills/`: `verify` (run the CI checks locally and summarise) and `add-escalation-rule`.

## Guardrails (hooks)

Configured in `.claude/settings.json`; the git hooks in `.githooks/` enforce the same for humans
(`scripts/install-git-hooks.sh`).

- Before `git push`: `scripts/check.sh` runs lint and tests for what changed; a failure blocks the push. Pushing to
  `main` and force-pushing are blocked.
- Before `git commit`: `scripts/scan_secrets.py` scans staged changes; a hit blocks the commit.
- Merging PRs, `terraform apply/destroy` and history rewrites are blocked for the agent: a person does them.
- After every edit to a `.py` file: ruff auto-fixes lint in that file and reports what it can't fix.

## Human approval points

The agent works on a branch and opens a PR. A person reviews and merges, runs live calls with real keys, applies
infrastructure, and decides anything that changes how Lena talks to customers.
