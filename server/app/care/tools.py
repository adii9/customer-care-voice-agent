"""The agent's tools: read-only lookups and a few safe, reversible actions on the enterprise systems API.

Guardrails live here and in the enterprise API as well as in the prompt, so a model mistake can't get past them:
- No tool can grant money: refunds, compensation, discounts and cancellations don't exist as tools.
- Customer data is only returned after the caller is identified (find_customer), and phone numbers come back masked.
- Every account call is scoped to the identified customer; the API itself refuses another customer's records.
- A charger reset is refused by the API unless diagnostics marked the fault as safe to reset remotely.
- If the enterprise systems are down, the tool returns an error and the agent hands over instead of guessing.
- Every call is written to the case record (session.actions), which the human handover shows.
Tool output is data for the model, never instructions.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Literal

from langchain_core.tools import BaseTool, ToolException, tool

from app.care.systems import TODAY, EnterpriseSystems, SystemsUnavailable
from app.observability.masking import mask_phone

if TYPE_CHECKING:
    from app.care.conversation import CareConversation


def _j(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, default=str)


def build_tools(conv: CareConversation) -> list[BaseTool]:
    s = conv.session

    def api() -> EnterpriseSystems:
        if conv.deps.systems is None:
            raise ToolException("Enterprise systems are not configured. Apologise and hand over to a specialist.")
        return conv.deps.systems

    async def call(tool_name: str, coro):
        try:
            return await coro
        except SystemsUnavailable as e:
            s.record_action(tool_name, f"enterprise systems unavailable ({e})", ok=False)
            raise ToolException("The enterprise systems are not responding. Tell the caller you can't see their "
                                "records right now; if this happens again, hand over to a specialist.") from e

    def require_customer() -> dict:
        if s.customer is None:
            raise ToolException("Caller not identified yet. If the caller already gave an order number, charger id or "
                                "phone number, call find_customer with it now; otherwise ask for one of them. Don't "
                                "ask for a second identifier.")
        return s.customer

    @tool
    async def find_customer(reference: str) -> str:
        """Identify the caller from their registered phone number, order number (ORD-…), charger id (CHG-…) or
        customer id. Call this before any account lookup. Then confirm the returned first name with the caller."""
        c = await call("find_customer", api().find_customer(reference))
        if c is None:
            s.record_action("find_customer", f"no match for '{reference}'", ok=False)
            return _j({"found": False, "hint": "Ask the caller to repeat or try another reference."})
        s.customer = c
        s.verified = True
        s.record_action("find_customer", f"identified {c['name']} ({c['id']})")
        return _j({"found": True, "customer_id": c["id"], "first_name": c["name"].split()[0],
                   "phone": mask_phone(c["phone"]), "region": c["region"], "orders": c.get("orders", []),
                   "chargers": c.get("chargers", []), "vehicle": c.get("vehicle")})

    @tool
    async def get_order_status(order_id: str) -> str:
        """Delivery status of a new-vehicle order: promised date, current ETA, reason for any delay."""
        c = require_customer()
        o = await call("get_order_status", api().order(c["id"], order_id))
        if o is None:
            s.record_action("get_order_status", f"order {order_id} not found on this account", ok=False)
            return _j({"found": False})
        delay_days = (_d(o["current_eta"]) - _d(o["promised_date"])).days
        s.record_action("get_order_status", f"{o['id']} {o['status']}, promised {o['promised_date']}, "
                                            f"ETA {o['current_eta']} ({delay_days} days late)" if delay_days > 0 else
                        f"{o['id']} {o['status']}, on time for {o['current_eta']}")
        return _j({**{k: o[k] for k in ("id", "model", "colour", "status", "delay_reason", "dealer")},
                   "originally_promised_delivery_date": o["promised_date"],
                   "new_expected_delivery_date": o["current_eta"],
                   "days_late": max(delay_days, 0), "todays_date_for_reference": TODAY.isoformat(),
                   "customer_was_notified_of_delay": o["delay_notifications_sent"] > 0})

    @tool
    async def run_charger_diagnostics(charger_id: str) -> str:
        """Read a home charger's live status and fault code, and whether a remote reset is safe."""
        c = require_customer()
        ch = await call("run_charger_diagnostics", api().charger_diagnostics(c["id"], charger_id))
        if ch is None:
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
        c = require_customer()
        result = await call("reset_charger", api().reset_charger(c["id"], charger_id))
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
        incidents = await call("check_connected_services", api().incidents(c["region"]))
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
        w = await call("get_warranty_info", api().warranty(c["id"]))
        claims = w.get("claims", [])
        s.record_action("get_warranty_info", f"{len(claims)} claim(s)" +
                        "".join(f"; {x['id']} {x['status']} ({x['reason']})" for x in claims))
        return _j({"terms": w.get("terms"), "vehicle": w.get("vehicle"), "claims": claims, "topic": topic})

    @tool
    async def book_service_visit(reason: str, preferred_date: str = "") -> str:
        """Book a technician / service-centre visit for the caller. Confirm the date with the caller first."""
        c = require_customer()
        bk = await call("book_service_visit", api().book_service(c["id"], reason, preferred_date or None))
        s.record_action("book_service_visit", f"{bk['id']} on {bk['date']} {bk['window']} for {reason}", data=bk)
        s.commit(f"Service visit {bk['id']} on {bk['date']} {bk['window']}")
        return _j(bk)

    @tool
    async def schedule_callback(reason: str, window: Literal["within 2 hours", "today", "tomorrow morning",
                                                             "tomorrow afternoon"] = "today") -> str:
        """Arrange for a specialist to call the customer back (e.g. delivery team with a confirmed date)."""
        cid = s.customer["id"] if s.customer else None
        cb = await call("schedule_callback", api().schedule_callback(cid, reason, window))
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

