# Customer-care voice agent (BMW concept demo)

> **Unofficial concept demo. Not affiliated with, endorsed by or connected to BMW AG.** "BMW" and model
> names are used only to show the idea in a familiar setting. No logos or brand assets are used. Every customer,
> order, VIN, fault, outage and warranty figure in the mock backend is illustrative, not BMW data or BMW policy.

A first-contact voice agent for a car maker's customer care, shown here for BMW Customer Care in Germany across the range:
petrol and diesel (3 Series, 5 Series, X1, X3, X5, M), plug-in hybrids and electric (iX, i4, i5). It answers a caller in
English, works out the complaint (delayed delivery, charging problem, app / connected-services fault, warranty or service
dispute), looks things up and takes safe actions, and hands the caller to a human specialist with a concise summary
when it shouldn't continue on its own: safety risks, legal threats, refund or compensation requests, a caller who asks
for a person or is very upset, or when it isn't confident it understands.

- **Speech in:** local Whisper (faster-whisper `base.en`, CPU, baked into the image) by default, so caller audio
  stays in the deployment. Hosted streaming STT (Deepgram Nova-3 or Sarvam) is opt-in
- **Reasoning:** Claude (Haiku 5.5 for the live agent and the analyst, Sonnet 5.5 for handover notes); the prototype
  calls the Claude API; in production reasoning goes through the BMW LLM API over the intranet
- **Speech out:** Kokoro, an open-weight 82M model on CPU, by default. Hosted streaming TTS (Deepgram Aura-2 or
  Sarvam Bulbul) is opt-in
- **Enterprise systems:** mock CRM, orders, Wallbox telemetry, connected services and warranty as a REST API in their
  own container (`enterprise/`), behind the same contract a gateway would expose
- **Media loop:** Pipecat (WebRTC, Silero VAD, Smart Turn end-of-turn detection, barge-in, streaming TTS)
- **Deployment:** Docker Compose (three containers: agent, enterprise API, PostgreSQL); a demo deployment on AWS ECS Fargate in `eu-central-1` via Terraform (ALB + WAF,
  Secrets Manager, DynamoDB, SQS, CloudWatch); the production target is intranet only and behind a phone number

![Architecture](docs/architecture/architecture.png)

The diagram is the BMW production target: behind a phone number, intranet only, Amazon Transcribe and Polly for speech
and the BMW LLM API for reasoning ([docs/production.md](docs/production.md)). The demo deployment that
`infra/terraform` builds today is [architecture-demo.png](docs/architecture/architecture-demo.png).

Design and trade-offs: [docs/design.md](docs/design.md) · How AI tools were used: [docs/ai-assisted-coding.md](docs/ai-assisted-coding.md)

## What you can try

Open the caller page, press **Start call** and talk (or type). The right-hand panel shows the case record filling in
live; the **Agent console** (`/console`) shows handovers as they arrive. [docs/demo-guide.md](docs/demo-guide.md)
lists every record in the mock systems, three calls that cover the brief, and how to check what the agent says.
Quick version:

| Say | What happens |
|---|---|
| "My X5 hasn't been delivered, order 2041." | Identifies Emma, finds her X5 xDrive40i 28 days late (an imported option package held at port), apologises, gives the new ETA, offers a delivery-team callback. **Resolved, no handover.** |
| "My iX won't charge on my home wallbox, my number is 0151 2330 3003." | Runs diagnostics on her BMW Wallbox: fault E-07, safe to reset remotely. Asks permission, tells you to unplug, resets it. **Resolved.** |
| "Wallbox CHG-7702 is sparking." | Safety rule fires before the model answers: safety instruction (stop, keep away, call 112), **urgent handover**. Diagnostics would also show E-21 earth leakage, which can't be reset remotely. |
| "Remote climatisation isn't working in the My BMW app, order 2041." | Finds the open app incident in Bavaria, explains the workaround and expected fix time. |
| "Is my X5 due for a service? My number is 0160 9440 4004." | Reads the vehicle record (X5 xDrive50e plug-in hybrid, oil service overdue) and offers a dealer-partner visit. **Resolved with a booking.** |
| "My suspension warranty claim was rejected, number 0160 9440 4004." | Explains claim WC-311 (rejected as impact damage) and the appeal window; hands over if you dispute it. |
| "I want a refund" · "Let me talk to a manager" · "I'll send a legal notice" | **Handover** with the right priority and a summary; the agent never promises money. |

![Caller page: a late-delivery call with the live case record](docs/screenshots/caller-page.png)

Every handover appears in the console with: priority and reason, triggers, a 2-3 sentence summary, what the customer
wants, the suggested next action, open questions, the customer card (phone masked), what the AI already did and
promised, and the full transcript.

## Run it

You need one API key: [Anthropic](https://console.anthropic.com/) (Claude). Speech runs locally in the container
(Whisper and Kokoro): no second key, and caller audio never leaves your machine, but it is slower on CPU (about 2.4 s
to the first audio of a reply on an M-series Mac). For a faster hosted voice, set `STT_PROVIDER` / `TTS_PROVIDER` to
`deepgram` with a [Deepgram](https://console.deepgram.com/) key (Aura-2: American, British and German voices; an EU
endpoint exists), or to `sarvam` with a Sarvam key (Indian English voices). Keys go in `server/.env`, which is
git-ignored. **No key is ever committed.**

```bash
cp server/.env.example server/.env    # then fill in ANTHROPIC_API_KEY
```

### Option A: Docker (recommended)

```bash
docker compose up --build
```

This starts three containers: `db` (PostgreSQL with the mock BMW data, seeded on start; on `127.0.0.1:5433`),
`enterprise` (the mock BMW enterprise systems as a REST API over that database on <http://localhost:8100>: every
record as live tables at `/`, OpenAPI docs at `/docs`) and `agent` (voice agent, caller page and console). Open
<http://localhost:8000> (caller) and <http://localhost:8000/console> (agent console). The first build takes a few
minutes (it bakes the Kokoro (~330 MB) and Whisper `base.en` (~145 MB) models into the image so containers start in seconds). The microphone works on
`localhost`; from another machine you need HTTPS (see the AWS deploy).

The compose file uses host networking because WebRTC audio travels over UDP on random ports. On Linux that just works.
On Docker Desktop (Mac/Windows) turn on *Settings → Resources → Network → Enable host networking* (Docker Desktop
4.34+). If you can't, keep the data in Docker and run only the agent on your machine (option B):

```bash
docker compose up -d --build db enterprise    # PostgreSQL + enterprise API on :8100
(cd web && npm ci && npm run build)            # caller page + console, served by the agent
cd server && uv sync && uv run python -m app.main   # agent on http://localhost:8000, talks to :8100
```

The text channel and the console work either way.

### Option B: local development

Requires Python 3.12 with [uv](https://docs.astral.sh/uv/) and Node 22.

```bash
cd enterprise && uv sync && uv run python -m mock_enterprise   # enterprise systems API on http://127.0.0.1:8100
#   (data in memory; for PostgreSQL: docker compose up -d db, then DATABASE_URL=postgresql://care:local-dev-password@127.0.0.1:5433/enterprise)
cd server && uv sync && uv run python -m app.main              # API + voice on http://127.0.0.1:8000
cd web && npm install && npm run dev                            # pages on http://localhost:5173 (proxies /api)
```

The server checks its configuration at startup and exits with a clear message if a key is missing. With local speech
(the default), the first start downloads Kokoro (~330 MB, cached in `~/.cache/pipecat`) and Whisper `base.en` (~145 MB, cached in
`~/.cache/huggingface`).

### Without a microphone: the text channel

The same agent (same prompt, tools, guardrails and handover) is available as text, from the caller page's input box or
the API:

```bash
SID=$(curl -s -X POST localhost:8000/api/text/sessions | python3 -c 'import sys,json; print(json.load(sys.stdin)["session_id"])')
curl -s localhost:8000/api/text/sessions/$SID/turns -H 'content-type: application/json' \
  -d '{"text": "My charger CHG-7702 is sparking"}' | python3 -m json.tool
curl -s localhost:8000/api/console/handovers | python3 -m json.tool
```

API docs: <http://localhost:8000/api/docs>.

## Tests

```bash
cd server
uv run pytest            # 161 tests, no network: a scripted model drives the real graph, tools, guard and handover
cd ../enterprise && uv run pytest   # the enterprise API contract: ownership, idempotency, auth
uv run pytest -m live    # 2 short conversations against the real Claude API (needs ANTHROPIC_API_KEY)
uv run ruff check .
```

What they cover:
- `tests/test_journeys.py`: end-to-end complaint journeys (delivery delay resolved with a callback; safe and unsafe
  charger resets; refund, legal, "talk to a person", repeated frustration; summary-model failure falls back to
  a rules summary; account data only after identification; other customers' orders never shown; prompt injection and
  card numbers flagged).
- `tests/test_policy.py`: every escalation rule, abuse/low-confidence/unclear-speech
  counters, PII masking.
- `tests/test_voice_brain.py`: the Pipecat brain wired to the conversation exactly as the voice pipeline does.
- `tests/test_api.py`: text channel → handover → console list/claim, console auth, input limits, model outage →
  fallback handover.
- `tests/test_orchestration_*.py`, `tests/test_filters.py`: the reused voice core (streaming, fillers, tool budget,
  barge-in, tool memory, unclear speech).

## Configuration

All settings are environment variables (`server/.env` locally, the ECS task definition on AWS);
[`server/.env.example`](server/.env.example) lists every one with its default. The main ones:

| Setting | Default | |
|---|---|---|
| `ANTHROPIC_API_KEY` | (required) | the only required key |
| `DEEPGRAM_API_KEY`, `SARVAM_API_KEY` | empty | only for hosted speech (opt-in through the providers below) |
| `STT_PROVIDER` | `whisper` | or `deepgram` / `sarvam` (hosted streaming, needs that key) |
| `SARVAM_STT_MODEL`, `SARVAM_TTS_MODEL`, `SARVAM_TTS_VOICE` | `saaras:v4`, `bulbul:v4-flash`, `neha_en_customer` | Sarvam's English customer-support voice |
| `WHISPER_MODEL`, `WHISPER_COMPUTE_TYPE` | `base.en`, `int8` | `small.en` is more accurate, roughly 3x slower on CPU |
| `AGENT_MODEL` / `ANALYST_MODEL` / `SUMMARY_MODEL` | `claude-haiku-5-5` / `claude-haiku-5-5` / `claude-sonnet-5-5` | |
| `TTS_PROVIDER` | `kokoro` | or `deepgram` (Aura-2) / `sarvam` (Bulbul), hosted, needs that key |
| `ENTERPRISE_API_URL`, `ENTERPRISE_API_TOKEN` | `http://127.0.0.1:8100`, empty | the enterprise systems API and its bearer token |
| `STORE_BACKEND` | `memory` | `aws` = DynamoDB + SQS |
| `CONSOLE_TOKEN` | empty | required in production; without it the console only answers on localhost |
| `MAX_CONCURRENT_CALLS`, `MAX_CALL_MINUTES` | `4`, `10` | |
| `WEBRTC_ICE_SERVERS`, `TURN_USERNAME`, `TURN_CREDENTIAL` | Google STUN | a TURN relay is needed when the server has no public IP |
| `LANGSMITH_API_KEY`, `LANGSMITH_PROJECT` | empty, `customer-care-voice-agent` | set the key to trace every call in LangSmith (below) |
| `LANGSMITH_ENDPOINT`, `LANGSMITH_MASK_PII` | US endpoint, `true` | EU: `https://eu.api.smith.langchain.com`; masking hides emails, phones, cards, VINs |

### Tracing with LangSmith (optional)

Set `LANGSMITH_API_KEY` in `server/.env` (a [LangSmith](https://smith.langchain.com) API key) and restart. Each voice
call then shows up in the project as one trace named **Voice call**: every caller turn (`Turn 1`, `Turn 2`, …) with
its Claude calls and tool calls, the analyst's read beside each turn, any **Escalation** (reason, priority, triggers,
who asked) and the **Handover summary**. The call's root run ends with the end reason, status, handover id and the
transcript. Text-channel sessions trace one turn at a time; all traces carry `thread_id` = the session id, so
LangSmith's Threads view groups a conversation. Without the key nothing is sent and nothing changes. In production the same traces go to Langfuse, self-hosted inside the BMW VPC.
Leave `LANGSMITH_TRACING` unset: tracing is switched on by the key, and the app's own switch is what applies the PII
masking.

## Deploy to AWS

[`infra/terraform`](infra/terraform/README.md): VPC (2 AZs, private subnets), ECS Fargate service with autoscaling,
ALB (HTTPS, sticky sessions) behind WAF, ECR, Secrets Manager + KMS, DynamoDB, SQS + DLQ, CloudWatch metrics, alarms
and dashboard. `terraform validate` passes; it has not been applied to a live account from this repository.

## Repository layout

```
server/app/
  care/            the customer-care domain
    prompt.py        system prompt, greeting, handover line
    tools.py         the agent's tools and their guardrails
    systems.py       HTTP client for the enterprise systems API (timeouts, errors -> handover)
    policy.py        escalation guard (deterministic rules on every turn)
    analyst.py       intent, sentiment and confidence beside each turn
    handover.py      the structured handover (Claude summary + rules fallback)
    conversation.py  per-contact core shared by voice and text
    session.py       the case record
    store.py         memory or DynamoDB + SQS
  orchestration/   LangGraph agent ↔ tools loop and the Pipecat brain processor (reused core)
  voice/           Pipecat pipeline, Sarvam/Whisper/Deepgram STT, Sarvam/Kokoro/Deepgram TTS, unclear-speech filter
  api/             HTTP API (WebRTC offer, text channel, console, health)
enterprise/        mock enterprise systems (CRM, orders, charger telemetry, connected services, warranty) as a
                   REST API in its own container
web/               caller page and agent console (TypeScript, Vite, Pipecat client)
infra/terraform/   AWS deployment
docs/              design note, production architecture, diagrams (draw.io, PNG, PDF + generator), AI-assisted coding note
```

## Known limitations

- Backend systems are mocked (`enterprise/`), but behind the same kind of REST contract a gateway would expose:
  ownership enforced per customer, idempotent writes, bearer auth. Pointing `ENTERPRISE_API_URL` at real APIs is
  the integration step.
- Browser calls only. In production the BMW Customer Care number on the contact centre transfers calls into the same
  pipeline over SIP; the architecture diagram and [docs/production.md](docs/production.md) show how.
- The handover is a queue entry plus a callback, not a live warm transfer: the browser call ends after the handover
  line. With telephony the same handover would ride along a warm transfer.
- In-memory session state per task: a task restart drops calls in progress (the ALB drains for 120 s on deploys).
