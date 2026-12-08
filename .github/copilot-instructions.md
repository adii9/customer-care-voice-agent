# Copilot instructions

Repository-wide guidance for GitHub Copilot (VS Code chat, agent mode and the coding agent). The Claude Code
equivalent is `CLAUDE.md`; keep the two in step.

## Project

A first-contact voice agent ("Lena") for BMW Customer Care in Germany (unofficial concept demo).
- `server/`: Python 3.12, FastAPI, Pipecat (WebRTC, VAD, STT/TTS), a LangGraph tool loop on Claude.
  `app/care/policy.py` is the deterministic escalation guard; `app/care/prompt.py` is the system prompt.
- `enterprise/`: mock CRM, orders, Wallbox, warranty as a FastAPI service in its own container.
- `web/`: caller page and agent console, Vite + TypeScript + Three.js.
- `infra/terraform/`: AWS `eu-central-1` target, never applied from this repo.

## Build and test

- `scripts/check.sh` runs lint and tests for the parts you changed (the same as CI and the pre-push hook).
- `cd server && uv run pytest -q && uv run ruff check .` · `cd enterprise && uv run pytest -q` · `cd web && npm run build`
- Tests use a scripted model (`server/tests/fake_chat.py`) and need no network or keys. `pytest -m live` needs a real
  key; only a person runs it.

## Rules

- Never read, print or commit secrets. Keys are in `server/.env` (git-ignored); use `server/.env.example`.
- Changes to the escalation guard need a test that the new phrase triggers and one that an everyday phrase doesn't.
- Lena never promises money, never states facts a tool didn't return, apologises at most once, and keeps spoken
  replies to one or two sentences.
- Mask personal data in logs and traces with `app/observability/masking.py`.
- Work on a branch and open a pull request. A person reviews and merges, runs live calls and applies infrastructure.

## Agents, prompts and hooks

- Custom agents in `.github/agents/`: `architect` (plans, read-only), `frontend` (web/ only), `test-writer`,
  `security-reviewer` (read-only). They hand off to each other with buttons in chat.
- Prompt files in `.github/prompts/`: `/verify`, `/add-escalation-rule`, `/review-pr`.
- Path-specific instructions in `.github/instructions/`.
- Hooks in `.github/hooks/guardrails.json` run `.claude/hooks/guard.py` before every tool call: tests before
  `git push`, a secret scan before `git commit`, no merges or `terraform apply` by the agent, no `.env` access.
