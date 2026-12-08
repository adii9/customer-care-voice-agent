"""Fixtures and rules of the mock enterprise systems: CRM, orders, charger telemetry, connected services, warranty.

Unofficial concept demo, not affiliated with or endorsed by BMW. Every customer, order, VIN, fault, incident and
warranty figure here is illustrative, not BMW data or BMW policy.

In production each of these is a separate system behind its own API. Here they are in-memory fixtures with the same
shape of answers, served over HTTP by `mock_enterprise.api` in their own container, so the agent only ever reaches
them through the network contract. Every lookup is keyed the way a caller can identify themselves on the phone:
registered phone number, order number, charger id or VIN.
"""

from __future__ import annotations

import copy
import os
import re
from dataclasses import dataclass, field
from datetime import date, timedelta

# "Today" for the demo: the real date, so the story stays current whenever it is shown (DEMO_TODAY=YYYY-MM-DD pins it).
TODAY = date.fromisoformat(os.environ["DEMO_TODAY"]) if os.environ.get("DEMO_TODAY") else date.today()


def d(days: int) -> str:
    """A date relative to today, as the systems store it."""
    return (TODAY + timedelta(days=days)).isoformat()


def _digits(text: str) -> str:
    return re.sub(r"\D", "", text or "")


def normalize_ref(ref: str) -> str:
    """'order 2041', 'ord-2041', 'O R D 2 0 4 1' -> 'ORD-2041' style keys; phone numbers -> last 10 digits."""
    raw = (ref or "").upper().replace(" ", "")
    for prefix in ("ORD", "CHG", "CUST", "WC", "SR"):
        m = re.search(rf"{prefix}-?(\d+)", raw)
        if m:
            return f"{prefix}-{m.group(1)}"
    digits = _digits(raw)
    if len(digits) >= 10:
        return digits[-10:]
    if len(digits) == 4:  # "order 2041" said without the prefix
        return f"ORD-{digits}"
    return raw


@dataclass
class Backend:
    customers: dict[str, dict] = field(default_factory=dict)
    orders: dict[str, dict] = field(default_factory=dict)
    chargers: dict[str, dict] = field(default_factory=dict)
    vehicles: dict[str, dict] = field(default_factory=dict)
    incidents: list[dict] = field(default_factory=list)
    warranty_claims: dict[str, dict] = field(default_factory=dict)
    bookings: list[dict] = field(default_factory=list)
    callbacks: list[dict] = field(default_factory=list)
    resets: list[str] = field(default_factory=list)

    # Identification

    def get_customer(self, customer_id: str) -> dict | None:
        return self.customers.get(customer_id)

    def find_customer(self, ref: str) -> dict | None:
        key = normalize_ref(ref)
        if key in self.customers:
            return self.customers[key]
        for c in self.customers.values():
            if _digits(c["phone"])[-10:] == key:
                return c
        if key in self.orders:
            return self.customers.get(self.orders[key]["customer_id"])
        if key in self.chargers:
            return self.customers.get(self.chargers[key]["customer_id"])
        return None

    # Lookups

    def order(self, ref: str) -> dict | None:
        return self.orders.get(normalize_ref(ref))

    def charger(self, ref: str) -> dict | None:
        return self.chargers.get(normalize_ref(ref))

    def owned_order(self, customer_id: str, ref: str) -> dict | None:
        o = self.order(ref)
        return o if o and o["customer_id"] == customer_id else None

    def owned_charger(self, customer_id: str, ref: str) -> dict | None:
        c = self.charger(ref)
        return c if c and c["customer_id"] == customer_id else None

    def account(self, customer: dict) -> dict:
        """The customer's profile plus the ids of what they own (what an agent sees after identification)."""
        cid = customer["id"]
        v = self.vehicle_for(cid)
        return {**customer,
                "orders": [o["id"] for o in self.orders.values() if o["customer_id"] == cid],
                "chargers": [x["id"] for x in self.chargers.values() if x["customer_id"] == cid],
                "vehicle": {k: v.get(k) for k in ("model", "vin", "powertrain", "delivered", "odometer_km",
                                                  "service_package", "next_service")} if v else None}

    def vehicle_for(self, customer_id: str) -> dict | None:
        return next((v for v in self.vehicles.values() if v["customer_id"] == customer_id), None)

    def incidents_for(self, region: str) -> list[dict]:
        return [i for i in self.incidents if i["region"] in (region, "ALL") and i["status"] != "resolved"]

    def claims_for(self, customer_id: str) -> list[dict]:
        return [c for c in self.warranty_claims.values() if c["customer_id"] == customer_id]

    # Actions (safe, reversible, logged)

    def reset_charger(self, customer_id: str, ref: str) -> dict:
        charger = self.owned_charger(customer_id, ref)
        if charger is None:
            return {"ok": False, "error": "no such charger on this account"}
        if not charger["fault"]["remote_reset_safe"]:
            return {"ok": False, "error": "remote reset is not allowed for this fault"}
        charger["status"] = "online"
        charger["fault"] = {"code": None, "description": "no fault", "remote_reset_safe": True, "safety": False}
        self.resets.append(charger["id"])
        return {"ok": True, "status": "online"}

    def book_service(self, customer_id: str, reason: str, preferred: str | None) -> dict:
        slot = TODAY + timedelta(days=2)
        booking = {"id": f"SR-{5100 + len(self.bookings)}", "customer_id": customer_id, "reason": reason,
                   "date": slot.isoformat(), "window": "10:00-13:00", "preferred": preferred or ""}
        self.bookings.append(booking)
        return booking

    def schedule_callback(self, customer_id: str | None, reason: str, window: str) -> dict:
        cb = {"id": f"CB-{700 + len(self.callbacks)}", "customer_id": customer_id, "reason": reason, "window": window}
        self.callbacks.append(cb)
        return cb


    # Whole-dataset views (the data page and /v1/admin/data)

    def tables(self) -> dict[str, list[dict]]:
        return {
            "customers": list(self.customers.values()),
            "orders": list(self.orders.values()),
            "vehicles": list(self.vehicles.values()),
            "wallboxes": [{**{k: v for k, v in c.items() if k != "fault"}, "fault_code": c["fault"]["code"],
                           "fault": c["fault"]["description"], "remote_reset_safe": c["fault"]["remote_reset_safe"],
                           "safety_issue": c["fault"]["safety"]} for c in self.chargers.values()],
            "warranty_claims": list(self.warranty_claims.values()),
            "incidents": list(self.incidents),
            "service_bookings": list(self.bookings),
            "callbacks": list(self.callbacks),
            "remote_resets": [{"charger_id": r} for r in self.resets],
        }

    def reset(self) -> None:
        fresh = demo_backend()
        self.__dict__.update(fresh.__dict__)


def demo_backend() -> Backend:
    """Fresh fixtures (each call gets its own copy, so one demo can't change another's data)."""
    b = Backend()
    b.customers = {
        "CUST-1001": {"id": "CUST-1001", "name": "Emma Clarke", "phone": "+49 151 4501 1001", "region": "BY",
                      "language": "en", "tier": "standard"},
        "CUST-1002": {"id": "CUST-1002", "name": "James Wilson", "phone": "+49 170 1002 2002", "region": "BE",
                      "language": "en", "tier": "standard"},
        "CUST-1003": {"id": "CUST-1003", "name": "Sophie Turner", "phone": "+49 151 2330 3003", "region": "HH",
                      "language": "en", "tier": "priority"},
        "CUST-1004": {"id": "CUST-1004", "name": "Oliver Bennett", "phone": "+49 160 9440 4004", "region": "NW",
                      "language": "en", "tier": "standard"},
    }
    b.orders = {
        "ORD-2041": {"id": "ORD-2041", "customer_id": "CUST-1001", "model": "BMW X5 xDrive40i M Sport", "colour": "Mineral White",
                     "status": "delayed", "promised_date": d(-1), "current_eta": d(9),
                     "delay_reason": "imported option package held at port; vehicle allocated, awaiting final fitment",
                     "dealer": "BMW dealer partner, München-Schwabing", "delay_notifications_sent": 0, "booking_amount_paid": True},
        "ORD-2042": {"id": "ORD-2042", "customer_id": "CUST-1002", "model": "BMW i4 eDrive40", "colour": "Brooklyn Grey",
                     "status": "in_transit", "promised_date": d(2), "current_eta": d(2),
                     "delay_reason": None, "dealer": "BMW dealer partner, Berlin-Charlottenburg", "delay_notifications_sent": 0,
                     "booking_amount_paid": True},
    }
    b.vehicles = {
        "WBY11CF02C0123456": {"vin": "WBY11CF02C0123456", "customer_id": "CUST-1003", "model": "BMW iX xDrive50",
                              "powertrain": "electric", "delivered": d(-270), "odometer_km": 18400,
                              "service_package": "BMW Service Inclusive (demo: active until 2028-03-13)",
                              "next_service": "due in about 6,000 km (condition based)"},
        "WBA21EV03R0067890": {"vin": "WBA21EV03R0067890", "customer_id": "CUST-1004", "model": "BMW X5 xDrive50e",
                              "powertrain": "plug-in hybrid", "delivered": d(-490), "odometer_km": 41200,
                              "service_package": None, "next_service": "overdue: engine oil service"},
    }
    b.chargers = {
        "CHG-7701": {"id": "CHG-7701", "customer_id": "CUST-1003", "type": "BMW Wallbox, 11 kW (home)", "status": "faulted",
                     "fault": {"code": "E-07", "description": "lost connection to the vehicle during the handshake",
                               "remote_reset_safe": True, "safety": False},
                     "firmware": "3.2.1", "last_session": f"{d(-1)}T22:10:00+01:00"},
        "CHG-7702": {"id": "CHG-7702", "customer_id": "CUST-1004", "type": "BMW Wallbox, 11 kW (home)", "status": "faulted",
                     "fault": {"code": "E-21", "description": "ground fault / earth leakage detected",
                               "remote_reset_safe": False, "safety": True},
                     "firmware": "3.2.1", "last_session": f"{d(-1)}T19:40:00+01:00"},
    }
    b.incidents = [
        {"id": "INC-88", "service": "My BMW app remote services (climatisation, lock)", "region": "BY",
         "status": "investigating", "summary": "Remote commands from the My BMW app time out for some vehicles in "
         "Bavaria", "workaround": "Use the key or the vehicle's own controls; app commands will recover "
         "automatically", "eta_fix": f"{d(0)}T18:00:00+01:00"},
    ]
    b.warranty_claims = {
        "WC-311": {"id": "WC-311", "customer_id": "CUST-1004", "vin": "WBA21EV03R0067890",
                   "part": "rear suspension arm", "status": "rejected", "reason": "damage assessed as impact damage",
                   "filed": d(-10), "appealable_until": d(20)},
    }
    return copy.deepcopy(b)


# Illustrative demo values, not BMW's actual warranty terms (the owner's warranty documents are authoritative).
WARRANTY_TERMS = {
    "note": "demo values for this concept prototype; the owner's warranty documents are authoritative",
    "vehicle": "2 years, unlimited kilometres (demo value)",
    "high_voltage_battery": "8 years or 160,000 km for EVs and plug-in hybrids (demo value)",
    "wallbox": "2 years (demo value)",
    "service_package": "BMW Service Inclusive covers scheduled maintenance for the term bought; repairs are separate",
    "exclusions": "impact damage, unauthorised modifications, commercial use",
}
