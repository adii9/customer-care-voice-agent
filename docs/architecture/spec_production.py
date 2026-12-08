"""BMW production target: intranet-only, reached by phone through the contact centre.

What changes from the demo (spec_demo.py):
- Callers phone a German number on the contact centre (Amazon Connect, or BMW's existing platform); the call reaches
  the agent over SIP through BMW's session border controller, never over the internet.
- The VPC has no internet gateway and no NAT. AWS services are reached through VPC endpoints; BMW systems (LLM API,
  API gateway, CI/CD, on-call) through the BMW network (Transit Gateway / Direct Connect).
- Amazon Transcribe and Amazon Polly for speech; the BMW LLM API instead of Amazon Bedrock.
- A handover goes back to the contact centre with the case id; the specialist gets the call and the summary.
"""

W, H = 2060, 1200
TITLE = "BMW Customer Care voice agent · production architecture (intranet only)"
SUBTITLE = ("1 customer calls · 2 contact centre transfers the call over SIP · 3 speech to text · 4 guard + agent turn on "
            "the BMW LLM API · 5 tools · 6 speech out · 7 handover saved · 8 call goes back to a specialist with the summary")

C = {
    "edge": ("#fdecea", "#d13212"), "data": ("#e8f1fd", "#3b48cc"), "ext": ("#eefaf0", "#1d8102"),
    "human": ("#f3ecfd", "#7d3fd1"), "inner": ("#ffffff", "#e07b00"), "ops": ("#fdf0f7", "#c7166f"),
    "client": ("#f2f3f3", "#545b64"), "corp": ("#eaf2fc", "#1c69d4"),
}

# Column grid inside the task (5 columns) and rows.
CX = [840, 1005, 1170, 1335, 1500]
CW = 150
R1, R2, R3 = 450, 600, 740
RH = 80
D1, D2 = 910, 1040  # AWS-managed data/ops rows under the VPC


def col(i, n=1):
    return CX[i], CX[i + n - 1] + CW - CX[i]


GROUPS = [
    ("cc", 285, 200, 260, 192, "Contact centre", "extg"),
    ("aws", 560, 200, 1140, 970, "AWS account in BMW's cloud landing zone · eu-central-1 (Frankfurt)", "aws"),
    ("apis", 820, 232, 840, 104, "AWS AI services · reached only through VPC endpoints", "extg"),
    ("vpc", 580, 360, 1100, 510,
     "VPC · private subnets in 2 AZs · no internet gateway, no NAT · joined to the BMW network via Transit Gateway", "vpc"),
    ("task", 820, 400, 840, 440, "ECS Fargate · voice agent service (×N copies, autoscaled)", "task"),
    ("corp", 1730, 200, 300, 970, "BMW corporate network (intranet)", "corpg"),
]

NODES = [
    # Key (no edges): what each colour stands for.
    ("lg_people", 40, 100, 300, 56, "Contact centre and people", "phone platform, specialists, console", "human"),
    ("lg_edge", 370, 100, 300, 56, "Entry points", "SIP and HTTPS, from the BMW network only", "edge"),
    ("lg_app", 700, 100, 300, 56, "Our voice agent", "one container image, runs as N copies", "inner"),
    ("lg_ai", 1030, 100, 300, 56, "AWS AI services", "speech in and out", "ext"),
    ("lg_data", 1360, 100, 300, 56, "AWS-managed data and operations", "storage, queues, logs, alarms", "data"),
    ("lg_corp", 1690, 100, 330, 56, "BMW intranet systems", "LLM API, enterprise APIs, CI/CD, on-call", "corp"),
    ("caller", 40, 240, 220, 80, "Customer", "calls the BMW Customer Care number from any phone", "client"),
    ("specialist", 40, 600, 220, 110, "Human specialist", "takes the call in the contact-centre workspace, "
     "summary shown on screen", "human"),

    ("connect", 300, 232, 230, 150, "Amazon Connect", "German +49 number · language menu · flow transfers to the "
     "agent over SIP with a case id · DE / EN skill queues (or BMW's existing contact-centre platform)", "human"),
    ("sbc", 300, 420, 230, 95, "Session border controller", "BMW DMZ · SIP over TLS + SRTP · accepts only the "
     "contact centre's addresses", "edge"),
    ("console", 300, 600, 230, 90, "Agent console", "live handover queue, opened on the BMW intranet", "human"),

    ("sipgw", 600, 440, 200, 115, "SIP media gateway", "answers the SIP call and streams its audio to the agent "
     "(e.g. AudioCodes VoiceAI Connect or FreeSWITCH)", "edge"),
    ("alb", 600, 600, 200, 80, "Internal load balancer", "HTTPS, BMW certificate · sign-in through BMW SSO", "edge"),
    ("langfuse", 600, 720, 200, 120, "Langfuse (self-hosted)", "traces every turn: prompts, tool calls, latency, "
     "cost · runs in the VPC · demo uses LangSmith", "ops"),

    ("rtc", CX[0], R1, CW, RH, "Phone audio transport", "8 kHz audio in / out · barge-in", "inner"),
    ("stt", CX[1], R1, CW, RH, "Speech to text", "Transcribe streaming · VAD · Smart Turn", "inner"),
    ("guard", CX[2], R1, CW, RH, "Escalation guard", "rules on every turn: safety, legal, refund, human", "inner"),
    ("brain", CX[3], R1, CW, RH, "Agent (LangGraph)", "LLM ↔ tools loop · fillers · time-boxed", "inner"),
    ("tts", CX[4], R1, CW, RH, "Text to speech", "Polly neural voice, German + English", "inner"),

    ("api", CX[0], R2, CW, RH, "FastAPI", "console API · health checks", "inner"),
    ("mask", CX[1], R2, CW, RH, "PII masking", "phones, cards, VINs, email in logs", "inner"),
    ("analyst", CX[2], R2, CW, RH, "Conversation analyst", "intent · sentiment · confidence", "inner"),
    ("handover", CX[3], R2, CW, RH, "Handover builder", "LLM summary, rules fallback", "inner"),
    ("tools", CX[4], R2, CW, RH, "Tools + guardrails", "identify first · safe actions · no refunds", "inner"),

    ("resil", CX[0], R3, CX[1] + CW - CX[0], 70, "Resilience", "health check · 120 s drain · model timeouts · "
     "AI failure → handover", "inner"),
    ("case", CX[2], R3, CW, 70, "Case record", "customer, actions, promises, triggers", "inner"),

    ("transcribe", 860, 254, 300, 70, "Amazon Transcribe", "streaming speech to text, de-DE + en; audio stays in "
     "AWS Frankfurt", "ext"),
    ("polly", 1340, 254, 300, 70, "Amazon Polly", "neural voices, German + English (or a BMW LLM API speech "
     "endpoint)", "ext"),

    ("llm", 1750, 232, 260, 100, "BMW LLM API", "agent, analyst and handover models · streaming + tool calling · "
     "no data leaves BMW", "corp"),
    ("gateway", 1750, 380, 260, 58, "BMW API gateway", "OAuth scopes per tool · quotas · audit", "corp"),
    ("crm", 1750, 448, 260, 46, "CRM / identity", "", "corp"),
    ("orders", 1750, 502, 260, 46, "Orders & delivery", "", "corp"),
    ("connected", 1750, 556, 260, 46, "ConnectedDrive / My BMW status", "", "corp"),
    ("warranty", 1750, 610, 260, 46, "Warranty & service (dealer DMS)", "", "corp"),
    ("wallbox", 1750, 664, 260, 46, "Wallbox telemetry", "", "corp"),
    ("ci", 1750, 900, 260, 92, "BMW CI/CD pipeline", "tests · image scan · Terraform plan / apply: dev → int → "
     "prod", "corp"),
    ("oncall", 1750, 1040, 260, 72, "On-call / IT service management", "receives the alarms", "corp"),

    ("secrets", CX[0], D1, CW, 72, "Secrets Manager", "KMS-encrypted · LLM API credential, console secret", "data"),
    ("cw", CX[1], D1, CW, 72, "CloudWatch", "logs, latency metric, dashboard", "ops"),
    ("ddb", CX[2], D1, CW, 72, "DynamoDB", "cases + handovers · PITR · KMS · TTL", "data"),
    ("sqs", CX[3], D1, CW, 72, "SQS", "handovers for the CRM + dead-letter queue", "data"),
    ("ecr", CX[4], D1, CW, 72, "ECR", "immutable, scanned images", "data"),
    ("alarms", CX[1], D2, CW, 72, "Alarms → SNS", "latency p90, errors, queue age", "ops"),
    ("lookup", CX[2], D2, CW, 72, "Handover lookup", "Lambda: contact flow reads the summary by case id", "data"),
    ("crmw", CX[3], D2, CW, 72, "CRM case writer", "Lambda · retries · DLQ", "data"),
]

LABEL_AT = {
    "1 · call": (280, 268), "2 · SIP + case id · 8 · back": (415, 400), "2 · SIP": (565, 452),
    "3 · audio": (1080, 342), "speech": (1575, 388), "4 · prompt / reply": (1700, 345), "6 · speech out": (1080, 556),
    "5": (1520, 578), "5 · REST": (1712, 600), "7": (1394, 592),
    "8 · flow reads summary": (272, 1000), "8 · call + summary": (150, 450), "keys at start": (915, 888),
    "logs + metrics": (1080, 888), "image": (1575, 888), "cases + handovers": (1245, 888), "into the CRM": (1670, 1076),
    "alerts": (1300, 1150), "image push": (1700, 930),
}

# Edges: (from, side, to, side, label, style, waypoints)  style: solid | dashed | media | both
EDGES = [
    ("caller", "r", "connect", "l@280", "1 · call", "media", []),
    ("connect", "b", "sbc", "t", "2 · SIP + case id · 8 · back", "both", []),
    ("sbc", "r", "sipgw", "l@467", "2 · SIP", "both", []),
    ("sipgw", "r@490", "rtc", "l", "", "media", []),
    ("rtc", "r", "stt", "l", "", "solid", []),
    ("stt", "t", "transcribe", "b@1080", "3 · audio", "dashed", []),
    ("stt", "r", "guard", "l", "3", "solid", []),
    ("guard", "r", "brain", "l", "4", "solid", []),
    ("brain", "t@1440", "llm", "b@1880", "4 · prompt / reply", "both", [(1440, 350), (1880, 350)]),
    ("brain", "r", "tts", "l", "6", "solid", []),
    ("tts", "t", "polly", "b@1575", "speech", "dashed", []),
    ("tts", "b", "rtc", "b", "6 · speech out", "solid", [(1575, 556), (915, 556)]),
    ("brain", "b@1450", "tools", "t", "5", "solid", [(1450, 578), (1575, 578)]),
    ("tools", "r", "gateway", "l", "5 · REST", "solid", [(1690, 640), (1690, 409)]),
    ("analyst", "t", "guard", "b", "", "solid", []),
    ("brain", "b@1380", "handover", "t@1380", "7", "solid", []),
    ("tools", "b", "case", "r", "", "solid", [(1575, 775)]),
    ("analyst", "b", "case", "t", "", "solid", []),
    ("case", "b", "ddb", "t", "cases + handovers", "solid", []),
    ("handover", "b", "sqs", "t", "", "solid", []),
    ("sqs", "b", "crmw", "t", "", "solid", []),
    ("crmw", "r", "crm", "l", "into the CRM", "solid", [(1720, 1076), (1720, 471)]),
    ("ddb", "b", "lookup", "t", "", "solid", []),
    ("connect", "l@375", "lookup", "b", "8 · flow reads summary", "solid", [(272, 375), (272, 1130), (1245, 1130)]),
    ("connect", "l@350", "specialist", "t", "8 · call + summary", "solid", [(150, 350)]),
    ("console", "l", "specialist", "r@645", "", "solid", []),
    ("console", "r@640", "alb", "l", "", "both", []),
    ("alb", "r", "api", "l", "", "solid", []),
    ("task", "l@780", "langfuse", "r@780", "", "dashed", []),
    ("secrets", "t", "task", "b@915", "keys at start", "dashed", []),
    ("task", "b@1080", "cw", "t", "logs + metrics", "dashed", []),
    ("ecr", "t", "task", "b@1575", "image", "dashed", []),
    ("cw", "b", "alarms", "t", "", "solid", []),
    ("alarms", "b", "oncall", "b", "alerts", "solid", [(1080, 1150), (1880, 1150)]),
    ("ci", "l", "ecr", "r", "image push", "solid", []),
]
