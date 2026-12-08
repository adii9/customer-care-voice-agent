# AI-assisted coding note

**Tool:** Claude Code (model: Claude Opus 5.5), used as a pair programmer in one working session, with a human setting
direction and reviewing.

**Starting point.** The voice core (Pipecat pipeline wiring, the LangGraph agent ↔ tools loop, filler phrases, tool
memory, the unclear-speech filter, the Kokoro TTS wrapper and their tests) was reused from an earlier voice-agent
project of mine, which was also built with AI assistance. It was copied in without its history and stripped of
everything unrelated (multi-tenant admin, outreach, telephony providers, databases).

**What the human decided.**
- Scope and stack: Claude API in the prototype (Bedrock in the target architecture), local Whisper and Kokoro for
  speech so only the Anthropic key is needed, AWS for deployment, reuse of the existing voice core, a public
  repository.
- After a first build, a BMW framing for Germany, the enterprise mocks as their own container, and Sarvam's
  customer-support voice for the fast hosted option (see the review pass below).
- The plan (extract the core, build the complaint domain, escalation and handover, then tests, Docker/AWS and docs),
  reviewed before work started.
- Final review of the behaviour and the documents, and the live voice test with real keys.

**What the AI did.**
- Drafted the complaint domain: system prompt, mock backend, tools with guardrails, the escalation guard and its rules,
  the conversation analyst, the handover builder, the case record and the stores.
- Adapted the reused core (policy notes per turn, call-control tools, removing platform dependencies).
- Wrote the API, the caller page and the agent console, the Dockerfile and compose file, the Terraform, CI, the
  diagram generator and these documents.
- Wrote the tests: scripted-model journeys through the real graph, tools, guard and handover; rules; API; the voice
  brain wiring.

**How the output was checked.**
- 148 automated tests pass for the agent and 7 for the enterprise API, with no network (`uv run pytest`); `ruff` is clean; the web build type-checks.
- The agent's Docker image was built and started in the first pass, and the health, page and text-channel endpoints
  were exercised against it. The review pass ran the enterprise service as a process and called it over a real socket,
  but could not build images (no Docker daemon in that sandbox).
- `terraform validate` passed in the first pass; after the review pass's Terraform edits, `terraform fmt` was checked
  locally and validation runs in CI. The stack has not been applied to an AWS account from this repository.
- The architecture diagram is generated from code and was rendered and visually checked.
- Not verified in the build sandbox, which could not reach Hugging Face: downloading the Whisper model and real
  transcription (tests use a stand-in model). The image's bake step and the first real call check it.
- Live calls with a real Claude key: run by the human before submission (`uv run pytest -m live` plus the
  demo scenarios in the README).

**Review pass (Claude Code in a project thread, with a second session on the developer's Mac).** The AI critiqued the
first version against the challenge's criteria and deliverables, and the human decided what to change:
- The AI ran sample phrases through the escalation rules and found false alarms ("the app crashed" and "accident
  damage" handed over as urgent safety) and missed hazards (a swelling battery). It also found that a charger reset
  didn't check ownership. Both were fixed with tests.
- The enterprise mocks moved into their own container behind a REST API (ownership per customer, idempotent writes,
  bearer token), as the brief asks; tests run the real API in-process.
- Re-targeted from India to BMW Customer Care in Germany: `eu-central-1`, GDPR framing, German keywords, Bedrock,
  Transcribe and Polly in the target diagram, local speech by default.
- The developer tested live calls on their Mac through a remote session that started the app. After hearing it, they
  chose Sarvam's English customer-support voice for the hosted option.
- The AI also found that German mobile numbers (+49, 13 digits) were flagged as card numbers by the guard and the log
  masking. It fixed both.

**Where AI needed correcting.** Diagram layout took several iterations (crossing edges, overlapping labels); the first
Docker image was 5 GB because of a cache path and a recursive `chown`, fixed by restructuring the layers; a test
assumption about when the background analyst's read lands was wrong and the test was rewritten to match the actual
(asynchronous) behaviour.
