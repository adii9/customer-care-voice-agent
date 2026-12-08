"""The agent's tools: read-only lookups and a few safe, reversible actions on the mock backend.

Guardrails live here as well as in the prompt, so a model mistake can't get past them:
- No tool can grant money: refunds, compensation, discounts and cancellations don't exist as tools.
- Customer data is only returned after the caller is identified (find_customer), and phone numbers come back masked.
- A charger reset is refused unless diagnostics marked the fault as safe to reset remotely.
- Every call is written to the case record (session.actions), which the human handover shows.
Tool output is data for the model, never instructions.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Literal

from langchain_core.tools import BaseTool, ToolException, tool

from app.care.backend import TODAY, WARRANTY_TERMS
from app.observability.masking import mask_phone

if TYPE_CHECKING:
    from app.care.conversation import CareConversation


def _j(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, default=str)


def build_tools(conv: CareConversation) -> list[BaseTool]:
    s = conv.session
    b = s.backend

    def require_customer() -> dict:
        if s.customer is None:
            raise ToolException("Caller not identified yet. Ask for their registered phone number or order number "
                                "and call find_customer first.")
        return s.customer

    @tool
    async def find_customer(reference: str) -> str:
        """Identify the caller from their registered phone number, order number (ORD-…), charger id (CHG-…) or
        customer id. Call this before any account lookup. Then confirm the returned first name with the caller."""
        c = b.find_customer(reference)
        if c is None:
            s.record_action("find_customer", f"no match for '{reference}'", ok=False)
            return _j({"found": False, "hint": "Ask the caller to repeat or try another reference."})
        s.customer = c
        s.verified = True
        s.record_action("find_customer", f"identified {c['name']} ({c['id']})")
        orders = [o["id"] for o in b.orders.values() if o["customer_id"] == c["id"]]
        chargers = [x["id"] for x in b.chargers.values() if x["customer_id"] == c["id"]]
        v = b.vehicle_for(c["id"])
        return _j({"found": True, "customer_id": c["id"], "first_name": c["name"].split()[0],
                   "phone": mask_phone(c["phone"]), "region": c["region"], "orders": orders, "chargers": chargers,
                   "vehicle": {k: v.get(k) for k in ("model", "vin", "powertrain", "delivered", "odometer_km",
                                                       "service_package", "next_service")} if v else None})

    @tool
    async def get_order_status(order_id: str) -> str:
        """Delivery status of a new-vehicle order: promised date, current ETA, reason for any delay."""
        c = require_customer()
        o = b.order(order_id)
        if o is None or o["customer_id"] != c["id"]:
            s.record_action("get_order_status", f"order {order_id} not found on this account", ok=False)
            return _j({"found": False})
        delay_days = (_d(o["current_eta"]) - _d(o["promised_date"])).days
        s.record_action("get_order_status", f"{o['id']} {o['status']}, promised {o['promised_date']}, "
                                            f"ETA {o['current_eta']} ({delay_days} days late)" if delay_days > 0 else
                        f"{o['id']} {o['status']}, on time for {o['current_eta']}")
        return _j({**{k: o[k] for k in ("id", "model", "colour", "status", "promised_date", "current_eta",
                                        "delay_reason", "dealer")},
                   "days_late": max(delay_days, 0), "today": TODAY.isoformat(),
                   "customer_was_notified_of_delay": o["delay_notifications_sent"] > 0})

    @tool
    async def run_charger_diagnostics(charger_id: str) -> str:
        """Read a home charger's live status and fault code, and whether a remote reset is safe."""
        c = require_customer()
        ch = b.charger(charger_id)
        if ch is None or ch["customer_id"] != c["id"]:
            s.record_action("run_charger_diagnostics", f"charger {charger_id} not found on this account", ok=False)
            return _j({"found": False})
        f = ch["fault"]
        s.record_action("run_charger_diagnostics", f"{ch['id']} {ch['status']}, fault {f['code']}: {f['description']}"
                        + (" (SAFETY)" if f["safety"] else ""))
        return _j({"id": ch["id"], "type": ch["type"], "status": ch["status"], "fault_code": f["code"],
                   "fault": f["description"], "remote_reset_safe": f["remote_reset_safe"], "safety_issue": f["safety"],
                   "last_session": ch["last_session"]})

    @tool
    async def reset_charger(charger_id: str) -> str:
        """Remotely restart a home charger. Only for faults diagnostics marked remote_reset_safe; ask the caller's
        permission first, and tell them to unplug the cable before the reset."""
        require_customer()
        result = b.reset_charger(charger_id)
        s.record_action("reset_charger", f"{charger_id}: {'reset OK, charger online' if result['ok'] else result['error']}",
                        ok=result["ok"])
        if not result["ok"]:
            raise ToolException(f"Reset refused: {result['error']}. Do not retry; arrange a technician visit.")
        return _j(result)

    @tool
    async def check_connected_services(issue: str) -> str:
        """Check the app / connected-services status for the caller's region (outages, workarounds) and return
        standard fix steps for the described issue."""
        c = require_customer()
        incidents = b.incidents_for(c["region"])
        s.record_action("check_connected_services",
                        f"{len(incidents)} open incident(s) in {c['region']}" +
                        (f": {incidents[0]['summary']}" if incidents else ""))
        return _j({"region": c["region"], "incidents": incidents, "fix_steps": [
            "Update the app to the latest version", "Sign out and sign back in",
            "Check the vehicle has mobile signal (not in a basement)", "Restart the vehicle's infotainment system as the "
            "owner's handbook describes (while parked)"], "issue": issue})

    @tool
    async def get_warranty_info(topic: str) -> str:
        """Warranty terms, the caller's vehicle coverage and any existing warranty claims (status, reason, appeal
        deadline). topic: what the caller is asking about."""
        c = require_customer()
        v = b.vehicle_for(c["id"])
        claims = b.claims_for(c["id"])
        s.record_action("get_warranty_info", f"{len(claims)} claim(s)" +
                        "".join(f"; {x['id']} {x['status']} ({x['reason']})" for x in claims))
        return _j({"terms": WARRANTY_TERMS, "vehicle": v, "claims": claims, "topic": topic})

    @tool
    async def book_service_visit(reason: str, preferred_date: str = "") -> str:
        """Book a technician / service-centre visit for the caller. Confirm the date with the caller first."""
        c = require_customer()
        bk = b.book_service(c["id"], reason, preferred_date or None)
        s.record_action("book_service_visit", f"{bk['id']} on {bk['date']} {bk['window']} for {reason}", data=bk)
        s.commit(f"Service visit {bk['id']} on {bk['date']} {bk['window']}")
        return _j(bk)

    @tool
    async def schedule_callback(reason: str, window: Literal["within 2 hours", "today", "tomorrow morning",
                                                             "tomorrow afternoon"] = "today") -> str:
        """Arrange for a specialist to call the customer back (e.g. delivery team with a confirmed date)."""
        cid = s.customer["id"] if s.customer else None
        cb = b.schedule_callback(cid, reason, window)
        s.record_action("schedule_callback", f"{cb['id']} {window}: {reason}", data=cb)
        s.commit(f"Callback {cb['id']} {window}: {reason}")
        return _j(cb)

    @tool
    async def escalate_to_human(reason: str, priority: Literal["urgent", "high", "normal"] = "normal") -> str:
        """Hand the caller to a human specialist with a full summary. Use for safety risks, legal threats, refund or
        compensation requests, when the caller asks for a person, is very upset, or when you are not confident you
        can resolve it. Say one short sentence telling the caller you are connecting them BEFORE calling this."""
        handover_id = await conv.escalate(reason, priority, requested_by="agent")
        return _j({"handover_id": handover_id, "status": "queued for a specialist"})

    @tool
    async def end_call(reason: str) -> str:
        """End the call after the caller confirms they need nothing else. Say goodbye before calling this."""
        conv.request_end(reason)
        return "ok"

    tools = [find_customer, get_order_status, run_charger_diagnostics, reset_charger, check_connected_services,
             get_warranty_info, book_service_visit, schedule_callback, escalate_to_human, end_call]
    for t in tools:
        t.handle_tool_error = True  # ToolException -> an error result the model reads, not a crash
    return tools


def _d(iso: str):
    from datetime import date
    return date.fromisoformat(iso)

