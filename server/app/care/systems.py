"""Client for the enterprise systems API (CRM, orders, charger telemetry, connected services, warranty).

The agent's tools reach enterprise data only through this HTTP contract. Locally it is the mock service in its own
container (`enterprise/`); in production it is an API gateway in front of the real systems. Ownership checks live on
the server side (every account resource is under /v1/customers/{id}/...), so a confused or manipulated model cannot
read or act on another customer's records.

Errors: a 404 becomes None (not found / not on this account); a 409 becomes {"ok": False, "error": ...}; anything else
(timeout, 5xx, unreachable) raises SystemsUnavailable, which the tools turn into a tool error so the agent hands over.
"""

from __future__ import annotations

import os
import uuid
from datetime import date
from urllib.parse import quote

import httpx

# The demo's "today": the real date (DEMO_TODAY=YYYY-MM-DD pins it; the mock service reads the same variable).
TODAY = date.fromisoformat(os.environ["DEMO_TODAY"]) if os.environ.get("DEMO_TODAY") else date.today()


class SystemsUnavailable(RuntimeError):
    pass


class EnterpriseSystems:
    def __init__(self, base_url: str, *, token: str = "", timeout: float = 3.0,
                 transport: httpx.AsyncBaseTransport | None = None):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        self._http = httpx.AsyncClient(base_url=base_url, headers=headers, timeout=timeout, transport=transport)

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _call(self, method: str, path: str, *, params=None, json=None, write: bool = False):
        headers = {"Idempotency-Key": uuid.uuid4().hex} if write else None
        try:
            r = await self._http.request(method, path, params=params, json=json, headers=headers)
        except httpx.HTTPError as e:
            raise SystemsUnavailable(f"enterprise systems unreachable: {type(e).__name__}") from e
        if r.status_code == 404:
            return None
        if r.status_code == 409:
            return {"ok": False, "error": r.json().get("detail", "refused")}
        if r.status_code >= 400:
            raise SystemsUnavailable(f"enterprise systems error {r.status_code} on {path}")
        return r.json()

    async def health(self) -> bool:
        try:
            return (await self._http.get("/health")).status_code == 200
        except httpx.HTTPError:
            return False

    # Identification and lookups

    async def find_customer(self, ref: str) -> dict | None:
        return await self._call("GET", "/v1/customers/lookup", params={"ref": ref})

    async def order(self, customer_id: str, order_id: str) -> dict | None:
        return await self._call("GET", f"/v1/customers/{customer_id}/orders/{_seg(order_id)}")

    async def charger_diagnostics(self, customer_id: str, charger_id: str) -> dict | None:
        return await self._call("GET", f"/v1/customers/{customer_id}/chargers/{_seg(charger_id)}/diagnostics")

    async def incidents(self, region: str) -> list[dict]:
        out = await self._call("GET", "/v1/incidents", params={"region": region})
        return (out or {}).get("incidents", [])

    async def warranty(self, customer_id: str) -> dict:
        return await self._call("GET", f"/v1/customers/{customer_id}/warranty") or {}

    # Safe actions

    async def reset_charger(self, customer_id: str, charger_id: str) -> dict:
        out = await self._call("POST", f"/v1/customers/{customer_id}/chargers/{_seg(charger_id)}/reset", write=True)
        return out if out is not None else {"ok": False, "error": "no such charger on this account"}

    async def book_service(self, customer_id: str, reason: str, preferred_date: str | None) -> dict:
        return await self._call("POST", f"/v1/customers/{customer_id}/service-bookings", write=True,
                                json={"reason": reason, "preferred_date": preferred_date})

    async def schedule_callback(self, customer_id: str | None, reason: str, window: str) -> dict:
        return await self._call("POST", "/v1/callbacks", write=True,
                                json={"customer_id": customer_id, "reason": reason, "window": window})


def _seg(value: str) -> str:
    """A caller-supplied id as one safe path segment (ids are spoken, so they arrive in many shapes)."""
    return quote((value or "").strip(), safe="")
