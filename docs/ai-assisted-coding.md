# AI-assisted coding note

**Tools:** Claude Code (model: Claude Opus 5.5). First as a single pair-programming session, then as a coordinator
running several Claude sessions in parallel, each on one workstream. A human set the direction, made every product
decision and approved every merge.

This note says what actually happened, in order. The reusable orchestration (agents, hooks, skills, Copilot
equivalents) was written **at the end**, to capture the way of working that emerged; it is described in
[ai-orchestration.md](ai-orchestration.md) and was not in place while the earlier phases ran.

## Why orchestrate at all

- **Context is the scarce resource.** One conversation that reads every file, runs every test and explores every
  dead end gets slower and less accurate as its context fills. Giving a focused job to a separate agent with its own
  context window keeps the main thread small: it gets the conclusion, not the 2,000 lines it took to reach it.
- **Specialisation.** An agent with a narrow brief and only the tools it needs does that job better and can't wander:
  a reviewer that can't edit files can't quietly "fix" what it should report; a test-writer that can only edit tests
  can't make a test pass by changing the code.
- **Parallelism.** Independent workstreams (front end, tracing, architecture) run at the same time.
- **Hooks are guardrails, not suggestions.** "Run the tests before pushing" in a prompt is a request the model can
  forget. A hook makes it deterministic: the push doesn't happen until the tests pass.
- **Humans stay on the irreversible steps.** Agents branch, edit, test and open PRs. People merge, spend money, touch
  production and decide how the product talks to customers.

## Phase 1: the first build (one Claude Code session)

**Starting point.** The voice core (Pipecat pipeline wiring, the LangGraph agent ↔ tools loop, filler phrases, tool
memory, the unclear-speech filter, the Kokoro TTS wrapper and their tests) was reused from an earlier voice-agent
project of mine, which was also built with AI assistance. It was copied in without its history and stripped of
everything unrelated (multi-tenant admin, outreach, telephony providers, databases).

**What the human decided:** scope and stack (Claude API in the prototype, the BMW LLM API in production; local Whisper and
Kokoro so only one key is needed; AWS; reuse of the voice core), and the plan (extract the core, build the complaint
domain, escalation and handover, then tests, Docker/AWS and docs), reviewed before work started.

**What the AI did:** drafted the complaint domain (system prompt, mock backend, tools with guardrails, the escalation
guard and its rules, the conversation analyst, the handover builder, the case record and stores); adapted the reused
core; wrote the API, caller page, agent console, Dockerfile and compose file, Terraform, CI (ruff, pytest, web build,
`terraform validate`, gitleaks), the diagram generator and the docs; wrote the tests (scripted-model journeys through
the real graph, tools, guard and handover; rules; API; voice wiring).

## Phase 2: critique and redesign (a coordinator with parallel workstreams)

The second pass ran as a Claude project: one **coordinator** conversation talked to me, and started a separate Claude
session (a "thread", with its own context window) for each workstream. Each thread worked on a branch and reported a
short result; the coordinator relayed it. Workstreams, several running at once:

| Workstream | What it did |
|---|---|
| Critique | Scored the first build against the challenge's criteria and deliverables; found the gaps below |
| Redesign | BMW Customer Care in Germany, enterprise mocks in their own container, demo data, prompt fixes |
| Tracing | LangSmith tracing of every turn, tool call, escalation and handover, with personal data masked |
| Front end | Three.js voice-reactive orb and dark theme for the caller page and console |
| Roadmap review | Read my other voice-agent repo's MCP / A2A integration to ground the "what's next" section |
| Architecture | Target architecture for BMW production (intranet-only VPC, phone line, deployment) |
| Walkthrough | A file-by-file explanation for presenting the code |
| Clean repo | Snapshot into a fresh repository with clean history for submission |
| Orchestration | The agents, hooks and Copilot files in this repository, and this note |

**What the critique found (and was fixed, with tests):** "the app crashed" and "accident damage" were handed over as
urgent safety risks while "my battery is swelling" triggered nothing; a Wallbox reset didn't check the charger
belonged to the caller; German mobile numbers (+49, 13 digits) were flagged as card numbers by the guard and the log
masking; the mock backends weren't in their own container as the brief asks.

**Human approval.** Every PR was reviewed and merged on my say-so; nothing reached `main` otherwise. I ran the live
voice calls on my own Mac through a remote session, with my own keys, and judged how Lena sounded.

### Where I overrode the AI

These came from listening to real test calls, which no test suite would have caught:

- **Accent.** The hosted voice spoke Indian English, wrong for a German customer-care line. I rejected it; the AI then
  checked the provider's catalogue, found its customer-support voices are all Indian English, and recommended a
  provider with British, American and German voices and EU data residency.
- **A pause treated as an escalation.** I said "give me a moment" and Lena started transferring me to a specialist.
  I asked for "Sure, take your time, I'm here" instead. It was fixed and replayed against the same phrase.
- **Too many apologies, too many words.** Lena said sorry on nearly every turn and answered "can you look me up by
  phone?" with a paragraph. I asked for one apology per call and short, human replies ("Sure, what's the phone number
  on your account?"). The prompt was changed and re-tested on three calls.
- **Data mismatch.** On one call Lena said she had found my account, then that she had no record of the order: my
  test had mixed one customer's order number with another's phone number, and the agent papered over it. I asked to
  see exactly what was in the backend. The fixes: English customer names, demo data where each order and phone number
  line up, dates relative to today, a rule to state only what a lookup returned, a live view of the records, and a
  Postgres container so interviewers can see the rows change during a call.

### Where the AI got it wrong and corrected itself

- It first described the agent loop as a plain SDK loop; it is a LangGraph graph. The coordinator corrected its own
  messages.
- After the date change, Lena read the new delivery date as today's date on a test call; found and fixed before I
  heard it.
- Earlier, in phase 1: the diagram layout took several iterations; the first Docker image was 5 GB (a cache path and
  a recursive `chown`); a test assumed the background analyst's result lands synchronously and was rewritten.

## Phase 3: making the orchestration reusable

The phase 2 pattern (a coordinator delegating to focused agents, deterministic checks, a human on merges) was then
written down as project configuration so anyone opening the repository gets it, in Claude Code and in VS Code Copilot:
five specialised agents (architect, frontend, test-writer, security-reviewer, conversation-reviewer), two skills,
hooks that run the tests before a push and scan for secrets before a commit, matching git hooks for humans, and the
Copilot custom agents, prompt files and hooks. The conversation-reviewer agent encodes the overrides above, so the
next prompt change is checked against them. See [ai-orchestration.md](ai-orchestration.md).

The hooks were tested in a scratch clone: a commit containing a fake Anthropic key and one adding a `.env` file were
both refused; a push with a broken escalation test was refused with the failing assertion, and went through once the
test was fixed; the agent guard blocked a PR merge, `terraform apply`, a push to `main`, a force-push and reading
`server/.env` (merge and `.env` blocks also checked in Copilot's payload format). Running the hooks inside a live
Claude Code or VS Code session is part of the demo script, not something this note claims was done.

## How the output was checked

- 148 automated tests pass for the agent and 7 for the enterprise API, with no network (`uv run pytest`); `ruff` is
  clean; the web build type-checks. CI runs all of this plus `terraform validate` and gitleaks on every PR.
- The agent's Docker image was built and started, and the health, page and text-channel endpoints were exercised.
- The stack has not been applied to an AWS account from this repository.
- Live calls with a real Claude key were run by me, on my machine, before submission.
