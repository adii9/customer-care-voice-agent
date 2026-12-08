"""The enterprise API contract: lookups, ownership, safe actions, idempotency and auth."""

import os

import httpx
import pytest

from mock_enterprise.api import create_app
from mock_enterprise.data import demo_backend


def client(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://enterprise")


def _stores():
    """The in-memory store always; PostgreSQL too when TEST_DATABASE_URL points at a database (CI runs both)."""
    yield "memory"
    if os.environ.get("TEST_DATABASE_URL"):
        yield "postgres"


@pytest.fixture(params=list(_stores()))
async def api(request):
    if request.param == "postgres":
        from mock_enterprise.pg import PgBackend
        store = PgBackend(os.environ["TEST_DATABASE_URL"])  # seeds fresh fixtures
    else:
        store = demo_backend()
    async with client(create_app(store, token="")) as c:
        yield c


async def test_lookup_by_order_returns_account(api):
    r = await api.get("/v1/customers/lookup", params={"ref": "order 2041"})
    assert r.status_code == 200
    body = r.json()
    assert body["id"] == "CUST-1001" and "ORD-2041" in body["orders"]


async def test_lookup_miss_is_404(api):
    assert (await api.get("/v1/customers/lookup", params={"ref": "ORD-9999"})).status_code == 404


async def test_order_of_another_customer_is_404(api):
    assert (await api.get("/v1/customers/CUST-1001/orders/ORD-2041")).status_code == 200
    assert (await api.get("/v1/customers/CUST-1002/orders/ORD-2041")).status_code == 404


async def test_cannot_reset_someone_elses_charger(api):
    r = await api.post("/v1/customers/CUST-1001/chargers/CHG-7701/reset")
    assert r.status_code == 404
    diag = (await api.get("/v1/customers/CUST-1003/chargers/CHG-7701/diagnostics")).json()
    assert diag["status"] == "faulted"


async def test_unsafe_fault_reset_is_refused(api):
    r = await api.post("/v1/customers/CUST-1004/chargers/CHG-7702/reset")
    assert r.status_code == 409 and "not allowed" in r.json()["detail"]


async def test_safe_reset_and_idempotent_booking(api):
    assert (await api.post("/v1/customers/CUST-1003/chargers/CHG-7701/reset")).json()["ok"] is True
    h = {"Idempotency-Key": "k1"}
    a = await api.post("/v1/customers/CUST-1003/service-bookings", json={"reason": "check"}, headers=h)
    b = await api.post("/v1/customers/CUST-1003/service-bookings", json={"reason": "check"}, headers=h)
    assert a.status_code == 201 and a.json() == b.json()


async def test_token_required_when_configured():
    async with client(create_app(token="s3cret")) as c:
        assert (await c.get("/v1/incidents", params={"region": "BY"})).status_code == 401
        ok = await c.get("/v1/incidents", params={"region": "BY"}, headers={"Authorization": "Bearer s3cret"})
        assert ok.status_code == 200
        assert (await c.get("/health")).status_code == 200


async def test_data_viewer_lists_records(api):
    page = await api.get("/")
    assert page.status_code == 200 and "Emma Clarke" in page.text and "ORD-2041" in page.text
    data = (await api.get("/v1/admin/data")).json()
    assert {"customers", "orders", "wallboxes", "warranty_claims"} <= data.keys()
