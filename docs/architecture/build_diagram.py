"""Builds the architecture diagram from one spec into three formats:
  architecture.drawio  (open in draw.io / diagrams.net and edit)
  architecture.svg     (rendered here; architecture.png and .pdf are made from it with headless Chrome)

    python docs/architecture/build_diagram.py && ./docs/architecture/render.sh
"""

from html import escape
from pathlib import Path

OUT = Path(__file__).parent
W, H = 1900, 1180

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


def mid(nid, side):
    x, y, w, h = box(nid)
    if "@" in side:
        s, at = side.split("@")
        at = float(at)
        return {"t": (at, y), "b": (at, y + h), "l": (x, at), "r": (x + w, at)}[s]
    return {"l": (x, y + h / 2), "r": (x + w, y + h / 2), "t": (x + w / 2, y), "b": (x + w / 2, y + h)}[side]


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

GROUP_STYLE = {
    "aws": ("none", "#232f3e", "8 4"), "vpc": ("none", "#1d8102", "6 4"), "task": ("#fffaf2", "#e07b00", ""),
    "extg": ("none", "#545b64", "6 4"),
}


def box(node_id):
    for n in NODES:
        if n[0] == node_id:
            return n[1], n[2], n[3], n[4]
    for g in GROUPS:
        if g[0] == node_id:
            return g[1], g[2], g[3], g[4]
    raise KeyError(node_id)


def _rel(nid, side):
    if "@" in side:
        x, y, w, h = box(nid)
        s, at = side.split("@")
        at = float(at)
        return {"t": (round((at - x) / w, 3), 0), "b": (round((at - x) / w, 3), 1),
                "l": (0, round((at - y) / h, 3)), "r": (1, round((at - y) / h, 3))}[s]
    return {"l": (0, 0.5), "r": (1, 0.5), "t": (0.5, 0), "b": (0.5, 1)}[side]


def _orth(p):
    """Insert corners so every segment is horizontal or vertical."""
    out = [p[0]]
    for x, y in p[1:]:
        px, py = out[-1]
        if px != x and py != y:
            out.append((x, py) if abs(x - px) > abs(y - py) else (px, y))
        out.append((x, y))
    return out


def anchor(a, b):
    """Connection points on the facing sides of boxes a and b."""
    ax, ay, aw, ah = box(a)
    bx, by, bw, bh = box(b)
    acx, acy, bcx, bcy = ax + aw / 2, ay + ah / 2, bx + bw / 2, by + bh / 2
    if bx >= ax + aw:  # b right of a
        return (ax + aw, acy), (bx, bcy)
    if bx + bw <= ax:  # b left of a
        return (ax, acy), (bx + bw, bcy)
    if by >= ay + ah:  # below
        return (acx, ay + ah), (bcx, by)
    return (acx, ay), (bcx, by + bh)


def svg() -> str:
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
             'font-family="Helvetica, Arial, sans-serif">',
             '<defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
             'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#4a5568"/></marker>'
             '<marker id="arrm" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
             'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#d13212"/></marker></defs>',
             f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
             '<text x="40" y="42" font-size="24" font-weight="700" fill="#16191f">BMW Customer Care voice agent (concept) · '
             'target architecture</text>',
             '<text x="40" y="66" font-size="13" fill="#545b64">Numbers follow one complaint: 1 audio in · 2 speech '
             'to text · 3 guard + agent turn · 4 tools · 5 speech out · 6 escalation → handover · 7 specialist</text>']
    for gid, x, y, w, h, label, style in GROUPS:
        fill, stroke, dash = GROUP_STYLE[style]
        parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="{fill}" stroke="{stroke}" '
                     f'stroke-width="1.6" {"stroke-dasharray=%s" % repr(dash) if dash else ""}/>')
        parts.append(f'<text x="{x + 12}" y="{y + 20}" font-size="13" font-weight="700" fill="{stroke}">'
                     f'{escape(label)}</text>')
    labels = []
    for a, sa, b, sb, label, style, pts in EDGES:
        p = [mid(a, sa), *pts, mid(b, sb)]
        p = _orth(p)
        colour = "#d13212" if style == "media" else "#4a5568"
        dash = 'stroke-dasharray="6 4"' if style in ("dashed", "media") else ""
        marker = "arrm" if style == "media" else "arr"
        d = " ".join(f"{x:.0f},{y:.0f}" for x, y in p)
        parts.append(f'<polyline points="{d}" fill="none" stroke="{colour}" stroke-width="1.5" {dash} '
                     f'marker-end="url(#{marker})"/>')
        if label:
            seg = max(range(len(p) - 1), key=lambda i: abs(p[i + 1][0] - p[i][0]) + abs(p[i + 1][1] - p[i][1]))
            (x1, y1), (x2, y2) = p[seg], p[seg + 1]
            if label in LABEL_AT:
                x1, y1 = x2, y2 = LABEL_AT[label]
            labels.append((label, colour, x1, y1, x2, y2))
    for label, colour, x1, y1, x2, y2 in labels:
        if True:
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            tw = 6.2 * len(label) + 8
            parts.append(f'<rect x="{mx - tw / 2:.0f}" y="{my - 10:.0f}" width="{tw:.0f}" height="16" rx="3" '
                         f'fill="#ffffff" opacity="0.92"/>')
            parts.append(f'<text x="{mx:.0f}" y="{my + 2:.0f}" font-size="11" text-anchor="middle" '
                         f'fill="{colour}">{escape(label)}</text>')
    for nid, x, y, w, h, title, sub, col in NODES:
        fill, stroke = C[col]
        parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{fill}" stroke="{stroke}" '
                     'stroke-width="1.4"/>')
        lines = _wrap(sub, int(w / 6.3)) if sub else []
        top = y + h / 2 - (len(lines) * 14) / 2 - (2 if lines else -5)
        parts.append(f'<text x="{x + w / 2}" y="{top:.0f}" font-size="13.5" font-weight="700" text-anchor="middle" '
                     f'fill="#16191f">{escape(title)}</text>')
        for i, line in enumerate(lines):
            parts.append(f'<text x="{x + w / 2}" y="{top + 16 + i * 14:.0f}" font-size="11" text-anchor="middle" '
                         f'fill="#414d5c">{escape(line)}</text>')
    parts.append("</svg>")
    return "\n".join(parts)


def _wrap(text: str, width: int) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > width and cur:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        lines.append(cur)
    return lines


def _cid(nid):
    return nid if any(n[0] == nid for n in NODES) else f"g_{nid}"


def drawio() -> str:
    cells = ['<mxCell id="0"/>', '<mxCell id="1" parent="0"/>']
    cells.append('<mxCell id="title" value="&lt;b&gt;BMW Customer Care voice agent (concept) · target architecture&lt;/b&gt;&lt;br&gt;'
                 '1 audio in · 2 speech to text · 3 guard + agent turn · 4 tools · 5 speech out · 6 escalation → '
                 'handover · 7 specialist" style="text;html=1;align=left;verticalAlign=top;fontSize=14;" vertex="1" '
                 'parent="1"><mxGeometry x="40" y="20" width="1200" height="50" as="geometry"/></mxCell>')
    for gid, x, y, w, h, label, style in GROUPS:
        fill, stroke, dash = GROUP_STYLE[style]
        st = (f"rounded=1;arcSize=2;whiteSpace=wrap;html=1;verticalAlign=top;align=left;spacingLeft=10;fontStyle=1;"
              f"fillColor={'none' if fill == 'none' else fill};strokeColor={stroke};fontColor={stroke};"
              f"{'dashed=1;' if dash else ''}container=0;")
        cells.append(f'<mxCell id="g_{gid}" value="{escape(label)}" style="{st}" vertex="1" parent="1">'
                     f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')
    for nid, x, y, w, h, title, sub, col in NODES:
        fill, stroke = C[col]
        value = escape(f"<b>{escape(title)}</b>" + (f"<br><font style='font-size:10px'>{escape(sub)}</font>" if sub else ""))
        st = f"rounded=1;whiteSpace=wrap;html=1;fillColor={fill};strokeColor={stroke};fontSize=12;"
        cells.append(f'<mxCell id="{nid}" value="{value}" style="{st}" vertex="1" parent="1">'
                     f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')
    for i, (a, sa, b, sb, label, style, pts) in enumerate(EDGES):
        colour = "#d13212" if style == "media" else "#4a5568"
        ex, ey = _rel(a, sa)
        nx, ny = _rel(b, sb)
        st = (f"edgeStyle=orthogonalEdgeStyle;rounded=0;endArrow=block;endFill=1;html=1;strokeColor={colour};"
              f"fontSize=10;fontColor={colour};{'dashed=1;' if style != 'solid' else ''}labelBackgroundColor=#ffffff;"
              f"exitX={ex};exitY={ey};exitDx=0;exitDy=0;entryX={nx};entryY={ny};entryDx=0;entryDy=0;")
        way = "".join(f'<mxPoint x="{x:.0f}" y="{y:.0f}"/>' for x, y in pts)
        cells.append(f'<mxCell id="e{i}" value="{escape(label)}" style="{st}" edge="1" parent="1" source="{_cid(a)}" '
                     f'target="{_cid(b)}"><mxGeometry relative="1" as="geometry">'
                     f'{f"<Array as=\"points\">{way}</Array>" if pts else ""}</mxGeometry></mxCell>')
    body = "\n        ".join(cells)
    return (f'<mxfile host="build_diagram.py">\n  <diagram id="arch" name="Architecture">\n'
            f'    <mxGraphModel dx="{W}" dy="{H}" grid="1" gridSize="10" guides="1" page="1" pageWidth="{W}" '
            f'pageHeight="{H}" math="0" shadow="0">\n      <root>\n        {body}\n      </root>\n'
            f'    </mxGraphModel>\n  </diagram>\n</mxfile>\n')


if __name__ == "__main__":
    (OUT / "architecture.svg").write_text(svg(), encoding="utf-8")
    (OUT / "architecture.drawio").write_text(drawio(), encoding="utf-8")
    print("wrote architecture.svg and architecture.drawio")
