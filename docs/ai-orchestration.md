# AI coding orchestration: setup and demo

How this repository is set up for AI-assisted development, in Claude Code and in VS Code Copilot, and a short script
to demo it. The story of how the prototype was actually built is in [ai-assisted-coding.md](ai-assisted-coding.md).

## The idea in one paragraph

One conversation that does everything fills its context window with file dumps, test logs and dead ends, and gets
worse as it goes. So the main conversation acts as a **coordinator**: it plans, delegates focused jobs to
**specialised agents** that each run in their own context window with only the tools they need, and gets back a short
conclusion instead of the raw material. **Hooks** make the rules that must never be skipped (tests before a push, no
secrets in a commit) deterministic, instead of hoping the model remembers them. **Humans approve** the steps that are
hard to undo: merging, live calls with real keys, infrastructure changes, and how the agent talks to customers.

## What's in the repo

| File | Claude Code | VS Code Copilot |
|---|---|---|
| Project memory | `CLAUDE.md` | `.github/copilot-instructions.md` + `.github/instructions/*.instructions.md` (per path) |
| Specialised agents | `.claude/agents/*.md` | `.github/agents/*.agent.md` (with handoff buttons) |
| Reusable procedures | `.claude/skills/*/SKILL.md` | `.github/prompts/*.prompt.md` (slash commands) |
| Guardrail hooks | `.claude/settings.json` | `.github/hooks/guardrails.json` |
| Shared hook logic | `.claude/hooks/guard.py`, `scripts/check.sh`, `scripts/scan_secrets.py` | same files |
| Git hooks (humans too) | `.githooks/pre-commit`, `.githooks/pre-push` | same |

Both tools call the same guard script, so the rules are written once. (Recent VS Code releases can also read
Claude-format agents from `.claude/agents` and hooks from `.claude/settings.json`; the Copilot-native files are here
so it works without relying on that.)

### Agents

| Agent | Job | Tools | Why it's separate |
|---|---|---|---|
| `architect` | Options, trade-offs, interfaces, files to change | read, search, web | Reads widely; only the plan comes back. Can't edit, so it can't "just start coding". |
| `frontend` | `web/`: caller page, console, Three.js orb | read, edit, terminal | Front-end context (Three.js, WebRTC client) stays out of the backend conversation. Scoped to `web/`. |
| `test-writer` | Tests first, or a failing test for a bug | read, edit, terminal | Long pytest output stays in its window; edits only test files, so it can't make a test pass by changing the code. |
| `security-reviewer` | Secrets, PII, guard bypasses, IAM | read, git diff | A fresh reviewer that didn't write the code, read-only. |
| `conversation-reviewer` (Claude) | How a prompt or rule change will *sound* on a call | read, git diff | Encodes the corrections a person made on real calls (below). |

Typical flow: `architect` → build (main thread or `frontend`) → `test-writer` → `security-reviewer` and
`conversation-reviewer` in parallel → a person reviews and merges the PR.

### Hooks and what they enforce

| When | What runs | Effect |
|---|---|---|
| Before `git push` (agent) | `guard.py` → `scripts/check.sh` | Lint + tests for the changed parts; failure blocks the push and the failing lines go back to the agent. Push to `main` and force-push blocked. |
| Before `git push` (anyone) | `.githooks/pre-push` → `scripts/check.sh` | Same checks for humans. A pass is cached per commit, so nothing runs twice. |
| Before `git commit` | `scan_secrets.py` (and gitleaks if installed) | Blocks API keys, tokens, private keys and `.env` files. CI runs gitleaks again on every PR. |
| Before reading/editing a file | `guard.py` | `.env`, `*.pem`, `*.key` are off limits, so keys never enter the model's context. |
| Before `gh pr merge`, `terraform apply/destroy`, history rewrites | `guard.py` | Blocked for the agent: human approval points. |
| After editing a `.py` file | `after_edit.sh` | ruff auto-fixes lint in that file and reports what it couldn't fix. |

Claude Code permissions in `.claude/settings.json` add a second layer: `git push` and `docker compose` ask first,
`terraform apply` and reading `.env` are denied.

## Set up

```bash
scripts/install-git-hooks.sh        # once per clone: git uses .githooks/
claude                              # Claude Code picks up CLAUDE.md, agents, skills and hooks automatically
code .                              # VS Code: Copilot picks up .github/ instructions, agents, prompts and hooks
```

In VS Code, repository hooks run only in a trusted workspace, and can be turned off with `chat.useHooks`.

## Five-minute demo

1. **Context isolation.** In Claude Code: *"Use the architect agent to plan adding a Postgres-backed case store."*
   Point at the result: a 40-line plan, while the agent read a dozen files in its own window. In VS Code, pick
   `architect` in the agent picker and press **Write the tests** to hand off.
2. **Tests before push.** Break a rule test (`sed -i 's/"legal" in found/"legal" not in found/' server/tests/test_policy.py`),
   commit, and ask the agent to push. The hook blocks it and hands back the failing assertion; the agent fixes it and
   pushes. Do the same by hand with `git push` to show the git hook.
3. **No secrets.** Add `ANTHROPIC_API_KEY = "sk-ant-api03-..."` to a Python file and commit: blocked, with the file
   and line. Ask the agent to `cat server/.env`: blocked.
4. **Human approval.** Ask the agent to merge the PR: blocked with "Merging is a human approval point".
5. **Parallel review.** *"Run the security-reviewer and conversation-reviewer on this branch in parallel."*

## Limits, said plainly

- Hooks guard the agent's tool calls and the local git workflow. They don't replace CI or branch protection, which
  remain the real gate (CI runs ruff, pytest, the web build, `terraform validate` and gitleaks on every PR).
- `git push --no-verify` skips the git hook; that's why CI exists.
- The pattern-based guard can be dodged by a determined agent (for example by writing a script that pushes). It is a
  guardrail against mistakes, not a sandbox; permissions and CI are the other layers.
