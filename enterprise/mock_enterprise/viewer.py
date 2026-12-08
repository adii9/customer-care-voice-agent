"""A read-only view of the mock systems' data: JSON for tools, and a small HTML page for people."""

from __future__ import annotations

from html import escape

from mock_enterprise.data import TODAY


def snapshot(b) -> dict:
    return {"today": TODAY.isoformat(), **b.tables()}


TITLES = {"customers": "Customers (CRM)", "orders": "Orders", "vehicles": "Vehicles", "wallboxes": "Wallboxes (telemetry)",
          "warranty_claims": "Warranty claims", "incidents": "Connected-services incidents",
          "service_bookings": "Service bookings made by the agent", "callbacks": "Callbacks scheduled by the agent",
          "remote_resets": "Remote resets done by the agent"}


def _table(rows: list[dict]) -> str:
    if not rows:
        return '<p class="empty">None yet.</p>'
    cols = list(dict.fromkeys(k for r in rows for k in r))
    head = "".join(f"<th>{escape(c)}</th>" for c in cols)
    body = "".join("<tr>" + "".join(f"<td>{escape(str(r.get(c, '')))}</td>" for c in cols) + "</tr>" for r in rows)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def render_tables(b) -> str:
    snap = snapshot(b)
    sections = "".join(f"<h2>{escape(TITLES[k])} <span>{len(v)}</span></h2>{_table(v)}"
                       for k, v in snap.items() if k != "today")
    return f"""<!doctype html><html><head><meta charset="utf-8"><meta http-equiv="refresh" content="5">
<title>Mock BMW enterprise data</title><style>
body{{font:14px/1.45 system-ui,sans-serif;margin:24px;color:#16191f;background:#f7f8fa}}
h1{{font-size:20px;margin:0}} .sub{{color:#5f6b7a;margin:4px 0 18px}}
h2{{font-size:14px;margin:22px 0 8px}} h2 span{{color:#5f6b7a;font-weight:400}}
table{{border-collapse:collapse;background:#fff;font-size:12.5px;width:100%}}
th,td{{border:1px solid #e1e4ea;padding:5px 8px;text-align:left;vertical-align:top}} th{{background:#eef1f5}}
.empty{{color:#5f6b7a;margin:0}}</style></head><body>
<h1>Mock BMW enterprise data</h1>
<p class="sub">Illustrative demo data, not BMW data. Today is {escape(snap['today'])}. Refreshes every 5 s, so changes
the agent makes during a call (resets, bookings, callbacks) appear here. JSON: /v1/admin/data · API docs: /docs</p>
{sections}</body></html>"""
