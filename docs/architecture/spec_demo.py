"""Demo deployment: what infra/terraform builds today (internet-facing browser demo, Claude via Bedrock as target).

Kept for reference; the production target is spec_production.py.
"""

W, H = 1900, 1180
TITLE = "BMW Customer Care voice agent (concept) · demo deployment"
SUBTITLE = ("Numbers follow one complaint: 1 audio in · 2 speech to text · 3 guard + agent turn · 4 tools · "
            "5 speech out · 6 escalation → handover · 7 specialist")

# Colours (AWS-ish categories)
C = {
    "edge": ("#fdecea", "#d13212"), "compute": ("#fff4e5", "#e07b00"), "data": ("#e8f1fd", "#3b48cc"),
    "ext": ("#eefaf0", "#1d8102"), "human": ("#f3ecfd", "#7d3fd1"), "inner": ("#ffffff", "#e07b00"),
    "ops": ("#fdf0f7", "#c7166f"), "client": ("#f2f3f3", "#545b64"),
}

# Column grid inside the task (5 columns) and rows.
CX = [600, 785, 970, 1155, 1340]  # column x
CW = 160
R1, R2, R3 = 330, 490, 630  # row y
RH = 80


def col(i, n=1):
    return CX[i], CX[i + n - 1] + CW - CX[i]


# Groups: (id, x, y, w, h, label, style)
GROUPS = [
    ("apis", 700, 84, 850, 116, "AWS AI services · eu-central-1 · via VPC endpoints", "extg"),
    ("aws", 290, 216, 1270, 940, "AWS · eu-central-1 (Frankfurt) · data stays in the EU", "aws"),
    ("vpc", 550, 250, 990, 560, "VPC · private subnets in 2 AZs · NAT per AZ", "vpc"),
    ("task", 570, 285, 950, 505, "ECS Fargate service · voice agent task (×N, autoscaled on CPU)", "task"),
    ("ent", 1590, 330, 290, 410, "Enterprise (mock: own container)", "extg"),
]

# Nodes: (id, x, y, w, h, title, subtitle, colour)
NODES = [
    ("caller", 40, 380, 200, 90, "Customer", "browser / mobile app · mic + speaker (WebRTC)", "client"),
    ("phone", 40, 500, 200, 70, "Phone caller (next phase)", "Amazon Connect / Twilio media stream", "client"),
    ("specialist", 40, 660, 200, 80, "Human specialist", "takes the call with the handover", "human"),

    ("turn", 320, 335, 200, 70, "TURN relay", "UDP media (tasks have no public IP)", "edge"),
    ("waf", 320, 420, 200, 60, "Route 53 · ACM · WAF", "TLS, managed rules, rate limit", "edge"),
    ("alb", 320, 500, 200, 60, "Application Load Balancer", "HTTPS · sticky · SSE", "edge"),
    ("console", 320, 660, 200, 80, "Agent console", "live handover queue (SSE), claim", "human"),

    ("rtc", *col(0)[:1], R1, CW, RH, "WebRTC transport", "audio in / out (aiortc)", "inner"),
    ("stt", CX[1], R1, CW, RH, "Speech to text", "Transcribe (prototype: Whisper) · VAD · Smart Turn", "inner"),
    ("guard", CX[2], R1, CW, RH, "Escalation guard", "rules on every turn: safety, legal, refund, human", "inner"),
    ("brain", CX[3], R1, CW, RH, "Agent (LangGraph)", "Claude ↔ tools loop · fillers · time-boxed", "inner"),
    ("tts", CX[4], R1, CW, RH, "Text to speech", "Polly neural voice (prototype: local Kokoro)", "inner"),

    ("api", CX[0], R2, CW, RH, "FastAPI", "offer · text channel · console API (token)", "inner"),
    ("mask", CX[1], R2, CW, RH, "PII masking", "phones, cards, VINs, email in logs", "inner"),
    ("analyst", CX[2], R2, CW, RH, "Conversation analyst", "intent · sentiment · confidence (beside the turn)", "inner"),
    ("handover", CX[3], R2, CW, RH, "Handover builder", "Claude summary, rules fallback", "inner"),
    ("tools", CX[4], R2, CW, RH, "Tools + guardrails", "identify first · read-only · safe actions · no refunds", "inner"),

    ("resil", CX[0], R3, CX[1] + CW - CX[0], 70, "Resilience", "health check · 120 s drain · model timeouts · AI failure → handover", "inner"),
    ("case", CX[2], R3, CW, 70, "Case record", "customer, actions, promises, triggers", "inner"),

    ("deepgram", 745, 112, 240, 72, "Amazon Transcribe", "streaming STT, en + de; audio stays in AWS EU", "ext"),
    ("claude", 1010, 112, 300, 72, "Amazon Bedrock · Claude", "Haiku 5.5 agent + analyst · Sonnet 5.5 handover (prototype: Claude API)", "ext"),
    ("aura", 1330, 112, 200, 72, "Amazon Polly", "neural voices, English + German", "ext"),

    ("gateway", 1610, 362, 250, 58, "API gateway", "OAuth scopes per tool · quotas · audit · idempotency", "edge"),
    ("crm", 1610, 435, 250, 48, "CRM / identity", "", "ext"),
    ("orders", 1610, 493, 250, 48, "Orders & delivery", "", "ext"),
    ("charger", 1610, 551, 250, 48, "Wallbox telemetry (OCPP)", "", "ext"),
    ("connected", 1610, 609, 250, 48, "ConnectedDrive / My BMW status", "", "ext"),
    ("warranty", 1610, 667, 250, 48, "Warranty & service (dealer DMS)", "", "ext"),

    ("secrets", CX[0], 850, CW, 72, "Secrets Manager + KMS", "API + console tokens", "data"),
    ("ecr", CX[1], 850, CW, 72, "ECR", "immutable, scanned images", "data"),
    ("ddb", CX[2], 850, CW, 72, "DynamoDB", "cases + handovers · PITR · KMS", "data"),
    ("sqs", CX[3], 850, CW, 72, "SQS handovers", "+ dead-letter queue", "data"),
    ("cw", CX[4], 850, CW, 72, "CloudWatch", "logs, latency metric, dashboard", "ops"),
    ("routing", 1140, 990, 190, 72, "Contact-centre routing", "Connect: skill-based queue, DE / EN", "human"),
    ("alarms", CX[4], 990, CW, 72, "Alarms → SNS", "latency p90, errors, queue age", "ops"),
]


LABEL_AT = {"audio": (840, 208), "text": (1475, 260), "3 · reply": (1235, 232), "5 · speech out": (870, 425),
            "6 · escalate": (1235, 455), "4 · REST": (1545, 515), "4": (1328, 470), "stream": (280, 582),
            "HTTPS": (282, 470), "1 · audio": (282, 352)}


# Edges: (from, side, to, side, label, style, waypoints)  style: solid | dashed | media
EDGES = [
    ("caller", "r", "turn", "l", "1 · audio", "media", [(280, 425), (280, 370)]),
    ("caller", "r", "waf", "l", "HTTPS", "solid", [(280, 425), (280, 450)]),
    ("turn", "r", "rtc", "l", "", "media", []),
    ("waf", "b", "alb", "t", "", "solid", []),
    ("alb", "r", "api", "l", "", "solid", []),
    ("phone", "r", "alb", "l", "stream", "dashed", [(280, 535), (280, 530)]),
    ("rtc", "r", "stt", "l", "", "solid", []),
    ("stt", "t", "deepgram", "b", "audio", "dashed", []),
    ("tts", "t@1440", "aura", "b@1440", "text", "dashed", []),
    ("stt", "r", "guard", "l", "2", "solid", []),
    ("guard", "r", "brain", "l", "3", "solid", []),
    ("brain", "t", "claude", "b@1235", "3 · reply", "solid", [(1235, 250), (1235, 184)]),
    ("brain", "r", "tts", "l", "5", "solid", []),
    ("tts", "b", "rtc", "b", "5 · speech out", "solid", [(1420, 425), (680, 425)]),
    ("brain", "b", "tools", "t", "4", "solid", [(1235, 470), (1420, 470)]),
    ("tools", "r", "ent", "l", "4 · REST", "solid", []),
    ("analyst", "t", "guard", "b", "", "solid", []),
    ("brain", "b", "handover", "t", "6 · escalate", "solid", []),
    ("tools", "b", "case", "r", "", "solid", [(1420, 665)]),
    ("analyst", "b", "case", "t", "", "solid", []),
    ("case", "b", "ddb", "t", "cases", "solid", []),
    ("handover", "b", "sqs", "t", "6 · route", "solid", []),
    ("api", "l", "console", "r", "SSE", "solid", [(540, 550), (540, 700)]),
    ("console", "l", "specialist", "r", "7", "solid", []),
    ("sqs", "b", "routing", "t", "", "solid", []),
    ("routing", "l", "specialist", "b", "7", "solid", [(125, 1026)]),
    ("secrets", "t", "task", "b@680", "keys at start", "dashed", []),
    ("ecr", "t", "task", "b@865", "image", "dashed", []),
    ("task", "b@1420", "cw", "t", "logs + metrics", "dashed", []),
    ("cw", "b", "alarms", "t", "", "solid", []),
]

