# AI-assisted coding note

**Tool:** Claude Code (model: Claude Opus 5.5), used as a pair programmer in one working session, with a human setting
direction and reviewing.

**Starting point.** The voice core (Pipecat pipeline wiring, the LangGraph agent ↔ tools loop, filler phrases, tool
memory, the unclear-speech filter, the Kokoro TTS wrapper and their tests) was reused from an earlier voice-agent
project of mine, which was also built with AI assistance. It was copied in without its history and stripped of
everything unrelated (multi-tenant admin, outreach, telephony providers, databases).

**What the human decided.**
- Scope and stack: Claude API directly rather than Bedrock, local Kokoro for speech, then (mid-build) English only with local
  Whisper instead of Deepgram for speech-to-text so only the Anthropic key is needed, AWS
  only for deployment, reuse of the existing voice core, a public repository.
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
- 133 automated tests pass (plus 7 for the enterprise API) with no network (`uv run pytest`); `ruff` is clean; the web build type-checks.
- The Docker image was built and started, and the health, page and text-channel endpoints were exercised against it.
- `terraform validate` passes. The stack has not been applied to an AWS account from this repository.
- The architecture diagram is generated from code and was rendered and visually checked.
- Not verified in the build sandbox, which could not reach Hugging Face: downloading the Whisper model and real
  transcription (tests use a stand-in model). The image's bake step and the first real call check it.
- Live calls with a real Claude key: run by the human before submission (`uv run pytest -m live` plus the
  demo scenarios in the README).

**Where AI needed correcting.** Diagram layout took several iterations (crossing edges, overlapping labels); the first
Docker image was 5 GB because of a cache path and a recursive `chown`, fixed by restructuring the layers; a test
assumption about when the background analyst's read lands was wrong and the test was rewritten to match the actual
(asynchronous) behaviour.
