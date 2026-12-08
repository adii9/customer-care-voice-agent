"""Renders an architecture spec (groups, nodes, edges) to SVG and draw.io.

The specs live beside this file: spec_production.py (BMW production target) and spec_demo.py (the demo deployment that
infra/terraform builds). build_diagram.py writes both; render.sh turns the SVGs into PNG and PDF.
"""

from html import escape
from pathlib import Path

OUT = Path(__file__).parent
S = None  # the spec module being rendered; set by build()

GROUP_STYLE = {
    "aws": ("none", "#232f3e", "8 4"), "vpc": ("none", "#1d8102", "6 4"), "task": ("#fffaf2", "#e07b00", ""),
    "extg": ("none", "#545b64", "6 4"), "corpg": ("#f7faff", "#1c69d4", "8 4"),
}


def mid(nid, side):
    x, y, w, h = box(nid)
    if "@" in side:
        s, at = side.split("@")
        at = float(at)
        return {"t": (at, y), "b": (at, y + h), "l": (x, at), "r": (x + w, at)}[s]
    return {"l": (x, y + h / 2), "r": (x + w, y + h / 2), "t": (x + w / 2, y), "b": (x + w / 2, y + h)}[side]


def box(node_id):
    for n in S.NODES:
        if n[0] == node_id:
            return n[1], n[2], n[3], n[4]
    for g in S.GROUPS:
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
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{S.W}" height="{S.H}" viewBox="0 0 {S.W} {S.H}" '
             'font-family="Helvetica, Arial, sans-serif">',
             '<defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
             'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#4a5568"/></marker>'
             '<marker id="arrm" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
             'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#d13212"/></marker></defs>',
             f'<rect width="{S.W}" height="{S.H}" fill="#ffffff"/>',
             f'<text x="40" y="42" font-size="24" font-weight="700" fill="#16191f">{escape(S.TITLE)}</text>',
             f'<text x="40" y="66" font-size="13" fill="#545b64">{escape(S.SUBTITLE)}</text>']
    for gid, x, y, w, h, label, style in S.GROUPS:
        fill, stroke, dash = GROUP_STYLE[style]
        parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="{fill}" stroke="{stroke}" '
                     f'stroke-width="1.6" {"stroke-dasharray=%s" % repr(dash) if dash else ""}/>')
        parts.append(f'<text x="{x + 12}" y="{y + 20}" font-size="13" font-weight="700" fill="{stroke}">'
                     f'{escape(label)}</text>')
    labels = []
    for a, sa, b, sb, label, style, pts in S.EDGES:
        p = [mid(a, sa), *pts, mid(b, sb)]
        p = _orth(p)
        colour = "#d13212" if style == "media" else "#4a5568"
        dash = 'stroke-dasharray="6 4"' if style in ("dashed", "media") else ""
        marker = "arrm" if style == "media" else "arr"
        start = f'marker-start="url(#{marker})"' if style == "both" else ""
        d = " ".join(f"{x:.0f},{y:.0f}" for x, y in p)
        parts.append(f'<polyline points="{d}" fill="none" stroke="{colour}" stroke-width="1.5" {dash} {start} '
                     f'marker-end="url(#{marker})"/>')
        if label:
            seg = max(range(len(p) - 1), key=lambda i: abs(p[i + 1][0] - p[i][0]) + abs(p[i + 1][1] - p[i][1]))
            (x1, y1), (x2, y2) = p[seg], p[seg + 1]
            if label in S.LABEL_AT:
                x1, y1 = x2, y2 = S.LABEL_AT[label]
            labels.append((label, colour, x1, y1, x2, y2))
    for label, colour, x1, y1, x2, y2 in labels:
        if True:
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            tw = 6.2 * len(label) + 8
            parts.append(f'<rect x="{mx - tw / 2:.0f}" y="{my - 10:.0f}" width="{tw:.0f}" height="16" rx="3" '
                         f'fill="#ffffff" opacity="0.92"/>')
            parts.append(f'<text x="{mx:.0f}" y="{my + 2:.0f}" font-size="11" text-anchor="middle" '
                         f'fill="{colour}">{escape(label)}</text>')
    for nid, x, y, w, h, title, sub, col in S.NODES:
        fill, stroke = S.C[col]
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
    return nid if any(n[0] == nid for n in S.NODES) else f"g_{nid}"


def drawio() -> str:
    cells = ['<mxCell id="0"/>', '<mxCell id="1" parent="0"/>']
    title = escape(f"<b>{escape(S.TITLE)}</b><br>{escape(S.SUBTITLE)}")
    cells.append(f'<mxCell id="title" value="{title}" style="text;html=1;align=left;verticalAlign=top;fontSize=14;" '
                 f'vertex="1" parent="1"><mxGeometry x="40" y="20" width="{S.W - 80}" height="50" as="geometry"/></mxCell>')
    for gid, x, y, w, h, label, style in S.GROUPS:
        fill, stroke, dash = GROUP_STYLE[style]
        st = (f"rounded=1;arcSize=2;whiteSpace=wrap;html=1;verticalAlign=top;align=left;spacingLeft=10;fontStyle=1;"
              f"fillColor={'none' if fill == 'none' else fill};strokeColor={stroke};fontColor={stroke};"
              f"{'dashed=1;' if dash else ''}container=0;")
        cells.append(f'<mxCell id="g_{gid}" value="{escape(label)}" style="{st}" vertex="1" parent="1">'
                     f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')
    for nid, x, y, w, h, title, sub, col in S.NODES:
        fill, stroke = S.C[col]
        value = escape(f"<b>{escape(title)}</b>" + (f"<br><font style='font-size:10px'>{escape(sub)}</font>" if sub else ""))
        st = f"rounded=1;whiteSpace=wrap;html=1;fillColor={fill};strokeColor={stroke};fontSize=12;"
        cells.append(f'<mxCell id="{nid}" value="{value}" style="{st}" vertex="1" parent="1">'
                     f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')
    for i, (a, sa, b, sb, label, style, pts) in enumerate(S.EDGES):
        colour = "#d13212" if style == "media" else "#4a5568"
        ex, ey = _rel(a, sa)
        nx, ny = _rel(b, sb)
        st = (f"edgeStyle=orthogonalEdgeStyle;rounded=0;endArrow=block;endFill=1;{'startArrow=block;startFill=1;' if style == 'both' else ''}html=1;strokeColor={colour};"
              f"fontSize=10;fontColor={colour};{'dashed=1;' if style in ('dashed', 'media') else ''}labelBackgroundColor=#ffffff;"
              f"exitX={ex};exitY={ey};exitDx=0;exitDy=0;entryX={nx};entryY={ny};entryDx=0;entryDy=0;")
        way = "".join(f'<mxPoint x="{x:.0f}" y="{y:.0f}"/>' for x, y in pts)
        cells.append(f'<mxCell id="e{i}" value="{escape(label)}" style="{st}" edge="1" parent="1" source="{_cid(a)}" '
                     f'target="{_cid(b)}"><mxGeometry relative="1" as="geometry">'
                     f'{f"<Array as=\"points\">{way}</Array>" if pts else ""}</mxGeometry></mxCell>')
    body = "\n        ".join(cells)
    return (f'<mxfile host="build_diagram.py">\n  <diagram id="arch" name="Architecture">\n'
            f'    <mxGraphModel dx="{S.W}" dy="{S.H}" grid="1" gridSize="10" guides="1" page="1" pageWidth="{S.W}" '
            f'pageHeight="{S.H}" math="0" shadow="0">\n      <root>\n        {body}\n      </root>\n'
            f'    </mxGraphModel>\n  </diagram>\n</mxfile>\n')


def build(spec, stem: str) -> None:
    """Write <stem>.svg and <stem>.drawio from a spec module."""
    global S
    S = spec
    (OUT / f"{stem}.svg").write_text(svg(), encoding="utf-8")
    (OUT / f"{stem}.drawio").write_text(drawio(), encoding="utf-8")
    print(f"wrote {stem}.svg and {stem}.drawio")
