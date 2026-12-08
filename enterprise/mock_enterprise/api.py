"""REST API over the mock enterprise systems. The agent's tools are thin HTTP clients of this contract.

Design points that carry over to the real integration (an API gateway in front of the CRM, order, telemetry and
warranty systems):
- Every account resource sits under /v1/customers/{customer_id}/..., so ownership is enforced here, not trusted to
  the agent: asking for another customer's order or charger is a 404.
- Write actions accept an Idempotency-Key header; a retried request returns the first result instead of acting twice.
- Optional bearer token (ENTERPRISE_API_TOKEN) between agent and API; a gateway would use OAuth client credentials
  with separate scopes for read and write tools.
- The OpenAPI document is served at /openapi.json and /docs.
"""

from __future__ import annotations

import os
import secrets
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from mock_enterprise.data import TODAY, WARRANTY_TERMS, Backend, demo_backend
from mock_enterprise.viewer import render_tables, snapshot


class ServiceBookingIn(BaseModel):
    reason: str = Field(min_length=1, max_length=500)
    preferred_date: str | None = None


class CallbackIn(BaseModel):
    customer_id: str | None = None
    reason: str = Field(min_length=1, max_length=500)
    window: Literal["within 2 hours", "today", "tomorrow morning", "tomorrow afternoon"] = "today"


def create_app(state=None, *, token: str | None = None) -> FastAPI:
    """state: the store to serve (Backend in memory or PgBackend); by default PostgreSQL when DATABASE_URL is set,
    else a fresh in-memory demo set. token: required bearer token, if any."""
    token = os.environ.get("ENTERPRISE_API_TOKEN", "") if token is None else token
    app = FastAPI(title="Mock BMW enterprise systems", version="1.0.0",
                  description="CRM, orders, charger telemetry, connected services and warranty (demo fixtures).")
    if state is None:
        dsn = os.environ.get("DATABASE_URL", "")
        if dsn:
            from mock_enterprise.pg import PgBackend  # PostgreSQL (the compose setup)
            state = PgBackend(dsn)
        else:
            state = demo_backend()  # in memory (local development without a database, tests)
    app.state.backend = state
    app.state.idempotency: dict[str, dict] = {}

    def db(request: Request) -> Backend:
        return request.app.state.backend

    def auth(authorization: str = Header(default="")) -> None:
        if token and not secrets.compare_digest(authorization, f"Bearer {token}"):
            raise HTTPException(401, "missing or wrong bearer token")

    def customer(customer_id: str, b: Backend = Depends(db)) -> dict:
        c = b.get_customer(customer_id)
        if c is None:
            raise HTTPException(404, "customer not found")
        return c

    def once(request: Request, key: str | None, make):
        """Run a write once per Idempotency-Key."""
        if not key:
            return make()
        cache = request.app.state.idempotency
        if key not in cache:
            cache[key] = make()
        return cache[key]

    @app.get("/health")
    async def health():
        return {"ok": True, "today": TODAY.isoformat()}

    v1 = [Depends(auth)]

    @app.get("/v1/customers/lookup", dependencies=v1)
    async def lookup(ref: str, b: Backend = Depends(db)):
        """Identify a caller by registered phone number, order number, charger id or customer id."""
        c = b.find_customer(ref)
        if c is None:
            raise HTTPException(404, "no customer matches that reference")
        return b.account(c)

    @app.get("/v1/customers/{customer_id}/orders/{order_id}", dependencies=v1)
    async def order(order_id: str, c: dict = Depends(customer), b: Backend = Depends(db)):
        o = b.owned_order(c["id"], order_id)
        if o is None:
            raise HTTPException(404, "no such order on this account")
        return o

    @app.get("/v1/customers/{customer_id}/chargers/{charger_id}/diagnostics", dependencies=v1)
    async def diagnostics(charger_id: str, c: dict = Depends(customer), b: Backend = Depends(db)):
        ch = b.owned_charger(c["id"], charger_id)
        if ch is None:
            raise HTTPException(404, "no such charger on this account")
        return ch

    @app.post("/v1/customers/{customer_id}/chargers/{charger_id}/reset", dependencies=v1)
    async def reset(request: Request, charger_id: str, c: dict = Depends(customer), b: Backend = Depends(db),
                    idempotency_key: str | None = Header(default=None)):
        result = once(request, idempotency_key, lambda: b.reset_charger(c["id"], charger_id))
        if not result["ok"]:
            raise HTTPException(404 if "no such" in result["error"] else 409, result["error"])
        return result

    @app.get("/v1/incidents", dependencies=v1)
    async def incidents(region: str, b: Backend = Depends(db)):
        """Open connected-services incidents affecting a region."""
        return {"region": region, "incidents": b.incidents_for(region)}

    @app.get("/v1/customers/{customer_id}/warranty", dependencies=v1)
    async def warranty(c: dict = Depends(customer), b: Backend = Depends(db)):
        return {"terms": WARRANTY_TERMS, "vehicle": b.vehicle_for(c["id"]), "claims": b.claims_for(c["id"])}

    @app.post("/v1/customers/{customer_id}/service-bookings", status_code=201, dependencies=v1)
    async def book(request: Request, body: ServiceBookingIn, c: dict = Depends(customer), b: Backend = Depends(db),
                   idempotency_key: str | None = Header(default=None)):
        return once(request, idempotency_key, lambda: b.book_service(c["id"], body.reason, body.preferred_date))

    @app.post("/v1/callbacks", status_code=201, dependencies=v1)
    async def callback(request: Request, body: CallbackIn, b: Backend = Depends(db),
                       idempotency_key: str | None = Header(default=None)):
        if body.customer_id and b.get_customer(body.customer_id) is None:
            raise HTTPException(404, "customer not found")
        return once(request, idempotency_key, lambda: b.schedule_callback(body.customer_id, body.reason, body.window))

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    async def data_viewer(b: Backend = Depends(db)):
        """Read-only page of every record, refreshed every 5 s: shows what the agent can look up and what its actions
        changed (resets, bookings, callbacks). Demo only; it is served on localhost in the compose file."""
        return render_tables(b)

    @app.get("/v1/admin/data", dependencies=v1)
    async def data(b: Backend = Depends(db)):
        """Every record as JSON (the same view as the page at /)."""
        return snapshot(b)

    @app.post("/v1/admin/reset-demo", dependencies=v1)
    async def reset_demo(request: Request):
        """Restore the demo fixtures (e.g. between demo runs)."""
        request.app.state.backend.reset()
        request.app.state.idempotency = {}
        return {"ok": True}

    return app
