"""The mock enterprise systems on PostgreSQL: the same interface as the in-memory `Backend`, backed by real tables.

Used when DATABASE_URL is set (the Docker Compose setup). On start the tables are created and filled with the demo
fixtures (`demo_backend()`), so dates stay relative to today and every demo starts from the same story. Anyone can
inspect the data directly:

    docker compose exec db psql -U care -d enterprise -c 'select * from orders'
"""

from __future__ import annotations

import threading
from datetime import timedelta

import psycopg
from psycopg.rows import dict_row

from mock_enterprise.data import TODAY, _digits, demo_backend, normalize_ref

SCHEMA = """
create table if not exists customers (
  id text primary key, name text not null, phone text not null, region text not null,
  language text not null, tier text not null);
create table if not exists orders (
  id text primary key, customer_id text not null references customers(id), model text not null, colour text,
  status text not null, promised_date date not null, current_eta date not null, delay_reason text, dealer text,
  delay_notifications_sent int not null default 0, booking_amount_paid boolean not null default false);
create table if not exists vehicles (
  vin text primary key, customer_id text not null references customers(id), model text not null, powertrain text,
  delivered date, odometer_km int, service_package text, next_service text);
create table if not exists wallboxes (
  id text primary key, customer_id text not null references customers(id), type text, status text not null,
  fault_code text, fault text, remote_reset_safe boolean not null, safety_issue boolean not null,
  firmware text, last_session timestamptz);
create table if not exists warranty_claims (
  id text primary key, customer_id text not null references customers(id), vin text, part text, status text,
  reason text, filed date, appealable_until date);
create table if not exists incidents (
  id text primary key, service text, region text, status text, summary text, workaround text, eta_fix timestamptz);
create table if not exists service_bookings (
  id text primary key, customer_id text references customers(id), reason text, date date, "window" text,
  preferred text, created_at timestamptz not null default now());
create table if not exists callbacks (
  id text primary key, customer_id text references customers(id), reason text, "window" text,
  created_at timestamptz not null default now());
create table if not exists remote_resets (
  id serial primary key, charger_id text not null, at timestamptz not null default now());
"""

TABLES = ["remote_resets", "callbacks", "service_bookings", "incidents", "warranty_claims", "wallboxes", "vehicles",
          "orders", "customers"]  # child tables first (for truncation)


def _plain(row: dict | None) -> dict | None:
    """Dates and timestamps as ISO strings, the shape the in-memory store returns."""
    if row is None:
        return None
    return {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in row.items()}


class PgBackend:
    def __init__(self, dsn: str, *, seed: bool = True):
        self._conn = psycopg.connect(dsn, autocommit=True, row_factory=dict_row)
        self._lock = threading.Lock()  # one connection, one statement at a time (a demo-sized service)
        with self._lock:
            self._conn.execute(SCHEMA)
        if seed:
            self.reset()

    def _all(self, sql: str, *args) -> list[dict]:
        with self._lock:
            return [_plain(r) for r in self._conn.execute(sql, args).fetchall()]

    def _one(self, sql: str, *args) -> dict | None:
        rows = self._all(sql, *args)
        return rows[0] if rows else None

    # Seed

    def reset(self) -> None:
        b = demo_backend()
        with self._lock, self._conn.transaction():
            cur = self._conn.cursor()
            cur.execute("truncate " + ", ".join(TABLES) + " restart identity")
            for c in b.customers.values():
                cur.execute("insert into customers values (%(id)s, %(name)s, %(phone)s, %(region)s, %(language)s, "
                            "%(tier)s)", c)
            for o in b.orders.values():
                cur.execute("insert into orders values (%(id)s, %(customer_id)s, %(model)s, %(colour)s, %(status)s, "
                            "%(promised_date)s, %(current_eta)s, %(delay_reason)s, %(dealer)s, "
                            "%(delay_notifications_sent)s, %(booking_amount_paid)s)", o)
            for v in b.vehicles.values():
                cur.execute("insert into vehicles values (%(vin)s, %(customer_id)s, %(model)s, %(powertrain)s, "
                            "%(delivered)s, %(odometer_km)s, %(service_package)s, %(next_service)s)", v)
            for ch in b.chargers.values():
                f = ch["fault"]
                cur.execute("insert into wallboxes values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                            (ch["id"], ch["customer_id"], ch["type"], ch["status"], f["code"], f["description"],
                             f["remote_reset_safe"], f["safety"], ch["firmware"], ch["last_session"]))
            for w in b.warranty_claims.values():
                cur.execute("insert into warranty_claims values (%(id)s, %(customer_id)s, %(vin)s, %(part)s, "
                            "%(status)s, %(reason)s, %(filed)s, %(appealable_until)s)", w)
            for i in b.incidents:
                cur.execute("insert into incidents values (%(id)s, %(service)s, %(region)s, %(status)s, %(summary)s, "
                            "%(workaround)s, %(eta_fix)s)", i)

    # Identification

    def get_customer(self, customer_id: str) -> dict | None:
        return self._one("select * from customers where id = %s", customer_id)

    def find_customer(self, ref: str) -> dict | None:
        key = normalize_ref(ref)
        if c := self.get_customer(key):
            return c
        for c in self._all("select * from customers"):
            if _digits(c["phone"])[-10:] == key:
                return c
        return (self._one("select c.* from customers c join orders o on o.customer_id = c.id where o.id = %s", key)
                or self._one("select c.* from customers c join wallboxes w on w.customer_id = c.id where w.id = %s",
                             key))

    def account(self, customer: dict) -> dict:
        cid = customer["id"]
        v = self.vehicle_for(cid)
        return {**customer,
                "orders": [r["id"] for r in self._all("select id from orders where customer_id = %s order by id", cid)],
                "chargers": [r["id"] for r in self._all("select id from wallboxes where customer_id = %s order by id",
                                                        cid)],
                "vehicle": {k: v.get(k) for k in ("model", "vin", "powertrain", "delivered", "odometer_km",
                                                  "service_package", "next_service")} if v else None}

    # Lookups (scoped to the customer)

    def owned_order(self, customer_id: str, ref: str) -> dict | None:
        return self._one("select * from orders where id = %s and customer_id = %s", normalize_ref(ref), customer_id)

    def owned_charger(self, customer_id: str, ref: str) -> dict | None:
        w = self._one("select * from wallboxes where id = %s and customer_id = %s", normalize_ref(ref), customer_id)
        if w is None:
            return None
        return {"id": w["id"], "customer_id": w["customer_id"], "type": w["type"], "status": w["status"],
                "fault": {"code": w["fault_code"], "description": w["fault"],
                          "remote_reset_safe": w["remote_reset_safe"], "safety": w["safety_issue"]},
                "firmware": w["firmware"], "last_session": w["last_session"]}

    def vehicle_for(self, customer_id: str) -> dict | None:
        return self._one("select * from vehicles where customer_id = %s limit 1", customer_id)

    def incidents_for(self, region: str) -> list[dict]:
        return self._all("select * from incidents where region in (%s, 'ALL') and status <> 'resolved'", region)

    def claims_for(self, customer_id: str) -> list[dict]:
        return self._all("select * from warranty_claims where customer_id = %s order by id", customer_id)

    # Actions

    def reset_charger(self, customer_id: str, ref: str) -> dict:
        w = self.owned_charger(customer_id, ref)
        if w is None:
            return {"ok": False, "error": "no such charger on this account"}
        if not w["fault"]["remote_reset_safe"]:
            return {"ok": False, "error": "remote reset is not allowed for this fault"}
        with self._lock, self._conn.transaction():
            self._conn.execute("update wallboxes set status = 'online', fault_code = null, fault = 'no fault', "
                               "remote_reset_safe = true, safety_issue = false where id = %s", (w["id"],))
            self._conn.execute("insert into remote_resets (charger_id) values (%s)", (w["id"],))
        return {"ok": True, "status": "online"}

    def book_service(self, customer_id: str, reason: str, preferred: str | None) -> dict:
        n = self._one("select count(*) as n from service_bookings")["n"]
        booking = {"id": f"SR-{5100 + n}", "customer_id": customer_id, "reason": reason,
                   "date": (TODAY + timedelta(days=2)).isoformat(), "window": "10:00-13:00", "preferred": preferred or ""}
        with self._lock:
            self._conn.execute('insert into service_bookings (id, customer_id, reason, date, "window", preferred) '
                               "values (%(id)s, %(customer_id)s, %(reason)s, %(date)s, %(window)s, %(preferred)s)",
                               booking)
        return booking

    def schedule_callback(self, customer_id: str | None, reason: str, window: str) -> dict:
        n = self._one("select count(*) as n from callbacks")["n"]
        cb = {"id": f"CB-{700 + n}", "customer_id": customer_id, "reason": reason, "window": window}
        with self._lock:
            self._conn.execute('insert into callbacks (id, customer_id, reason, "window") '
                               "values (%(id)s, %(customer_id)s, %(reason)s, %(window)s)", cb)
        return cb

    # Whole-dataset views

    def tables(self) -> dict[str, list[dict]]:
        return {
            "customers": self._all("select * from customers order by id"),
            "orders": self._all("select * from orders order by id"),
            "vehicles": self._all("select * from vehicles order by customer_id"),
            "wallboxes": self._all("select * from wallboxes order by id"),
            "warranty_claims": self._all("select * from warranty_claims order by id"),
            "incidents": self._all("select * from incidents order by id"),
            "service_bookings": self._all("select * from service_bookings order by created_at"),
            "callbacks": self._all("select * from callbacks order by created_at"),
            "remote_resets": self._all("select charger_id, at from remote_resets order by id"),
        }
