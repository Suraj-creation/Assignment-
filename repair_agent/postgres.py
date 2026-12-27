"""PostgreSQL: customers, visits, technicians, waiting list, call responses and the schedule."""

import atexit
import json
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

from psycopg.errors import UniqueViolation
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .config import ROOT, settings


@lru_cache
def pool() -> ConnectionPool:
    # autocommit + dict_row are what LangGraph's PostgresSaver needs too, so both share this pool.
    connections = ConnectionPool(
        settings().postgres_url,
        min_size=1,
        max_size=12,
        kwargs={"autocommit": True, "row_factory": dict_row, "prepare_threshold": 0},
        open=True,
    )
    atexit.register(connections.close)
    return connections


def query(sql: str, *params) -> list[dict]:
    with pool().connection() as conn:
        cursor = conn.execute(sql, params)
        return cursor.fetchall() if cursor.description else []


def create_schema() -> None:
    with pool().connection() as conn:
        # prepare=False: a prepared statement may hold only one command, the file has many
        conn.execute((Path(__file__).parent / "schema.sql").read_text(encoding="utf-8"), prepare=False)


def reset_mock_data(day: date) -> None:
    """Load the mock data: 10 visits on `day`, 3 technicians, 4 waiting customers."""
    data = json.loads((ROOT / "data" / "mock_data.json").read_text(encoding="utf-8"))
    with pool().connection() as conn, conn.transaction():
        conn.execute(
            "TRUNCATE customers, technicians, technician_slots, visits, waiting_list, "
            "call_responses, schedule CASCADE"
        )
        for t in data["technicians"]:
            conn.execute("INSERT INTO technicians VALUES (%s, %s, %s)", (t["id"], t["name"], t["skills"]))
            for slot in t["slots"]:
                conn.execute("INSERT INTO technician_slots VALUES (%s, %s)", (t["id"], slot))
        for c in data["customers"]:
            conn.execute(
                "INSERT INTO customers (id, name, phone, language, address) "
                "VALUES (%(id)s, %(name)s, %(phone)s, %(language)s, %(address)s)",
                c,
            )
        for v in data["visits"]:
            conn.execute(
                "INSERT INTO visits (id, customer_id, appliance) VALUES (%s, %s, %s)",
                (v["id"], v["customer_id"], v["appliance"]),
            )
            conn.execute(
                "INSERT INTO schedule (visit_id, technician_id, service_date, slot) VALUES (%s, %s, %s, %s)",
                (v["id"], v["technician_id"], day, v["slot"]),
            )
        for w in data["waiting_list"]:
            conn.execute(
                "INSERT INTO waiting_list (id, customer_id, appliance, problem, preferred_slots, "
                "waiting_since) VALUES (%s, %s, %s, %s, %s, %s)",
                (w["id"], w["customer_id"], w["appliance"], w["problem"], w["preferred_slots"],
                 day - timedelta(days=w["waiting_days"])),
            )  # fmt: skip


# --- Visits and customers ------------------------------------------------------------------


def get_visit(visit_id: str) -> dict | None:
    """The visit with its customer and current slot. The phone number is left out on purpose:
    this dict goes into graph state and traces."""
    rows = query(
        "SELECT v.id, v.customer_id, v.appliance, v.problem, v.landmark, v.status, v.source, "
        "c.name AS customer, c.language, c.address, c.do_not_call, "
        "s.technician_id, s.service_date::text AS service_date, s.slot, s.status AS slot_status, "
        "t.name AS technician "
        "FROM visits v JOIN customers c ON c.id = v.customer_id "
        "LEFT JOIN schedule s ON s.visit_id = v.id LEFT JOIN technicians t ON t.id = s.technician_id "
        "WHERE v.id = %s",
        visit_id,
    )
    return rows[0] if rows else None


def visits_to_confirm(day: date) -> list[str]:
    rows = query(
        "SELECT v.id FROM visits v JOIN schedule s ON s.visit_id = v.id "
        "WHERE s.service_date = %s AND v.status = 'booked' ORDER BY v.id",
        day,
    )
    return [r["id"] for r in rows]


def set_visit(visit_id: str, status: str) -> None:
    query("UPDATE visits SET status = %s, updated_at = now() WHERE id = %s", status, visit_id)


def save_details(visit_id: str, problem: str | None, landmark: str | None) -> None:
    query(
        "UPDATE visits SET problem = COALESCE(%s, problem), landmark = COALESCE(%s, landmark), "
        "updated_at = now() WHERE id = %s",
        problem, landmark, visit_id,
    )  # fmt: skip


def set_do_not_call(customer_id: str) -> None:
    query(
        "UPDATE customers SET do_not_call = TRUE, "
        "do_not_call_at = COALESCE(do_not_call_at, now()) WHERE id = %s",
        customer_id,
    )


def save_response(
    call_id: str, turn: int, visit: dict, attempt: int, kind: str, key: str | None, meaning: str
) -> None:
    query(
        "INSERT INTO call_responses "
        "(call_id, turn, visit_id, customer_id, attempt, kind, key_pressed, meaning) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (call_id, turn) DO NOTHING",
        call_id, turn, visit["id"], visit["customer_id"], attempt, kind, key, meaning,
    )  # fmt: skip


# --- Schedule ------------------------------------------------------------------------------


def open_slots(
    appliance: str, first_day: date, last_day: date, windows: list[str] | None = None
) -> list[dict]:
    """Free slots of technicians who can repair this appliance, earliest first."""
    return query(
        "SELECT t.id AS technician_id, d::date::text AS service_date, ts.slot "
        "FROM generate_series(%s::date, %s::date, '1 day') d "
        "JOIN technicians t ON %s = ANY (t.skills) "
        "JOIN technician_slots ts ON ts.technician_id = t.id "
        "LEFT JOIN schedule s ON s.technician_id = t.id AND s.slot = ts.slot "
        "     AND s.service_date = d::date "
        "WHERE s.visit_id IS NULL AND (%s::text[] IS NULL OR ts.slot = ANY (%s)) "
        "ORDER BY d, ts.slot, t.id",
        first_day, last_day, appliance, windows, windows,
    )  # fmt: skip


def take_slot(
    visit_id: str, technician_id: str, day: date | str, slot: str, status: str, reason: str
) -> bool:
    """Book this exact slot, giving up the visit's old one in the same statement.

    False means someone else has it. The UNIQUE constraint decides, so two calls racing for one
    slot can never both win, and the loser keeps the slot it already had."""
    try:
        query(
            "INSERT INTO schedule (visit_id, technician_id, service_date, slot, status, reason) "
            "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (visit_id) DO UPDATE SET "
            "technician_id = EXCLUDED.technician_id, service_date = EXCLUDED.service_date, "
            "slot = EXCLUDED.slot, status = EXCLUDED.status, reason = EXCLUDED.reason, "
            "updated_at = now()",
            visit_id, technician_id, day, slot, status, reason,
        )  # fmt: skip
        return True
    except UniqueViolation:
        return False


def book_first_free(visit_id: str, appliance: str, day: str, slot: str, reason: str) -> bool:
    """Book any suitable technician for this day and window."""
    day = date.fromisoformat(day)
    return any(
        take_slot(visit_id, free["technician_id"], day, slot, "confirmed", reason)
        for free in open_slots(appliance, day, day, [slot])
    )


def set_slot_status(visit_id: str, status: str, reason: str) -> None:
    query(
        "UPDATE schedule SET status = %s, reason = %s, updated_at = now() WHERE visit_id = %s",
        status, reason, visit_id,
    )  # fmt: skip


def release_slot(visit_id: str) -> None:
    query("DELETE FROM schedule WHERE visit_id = %s", visit_id)


def schedule_for(day: date) -> list[dict]:
    """Every working slot of the day by technician, including open ones."""
    sql = (ROOT / "queries" / "schedule_by_technician.sql").read_text(encoding="utf-8").replace(":day", "%s")
    return query(sql, day)


# --- Waiting list --------------------------------------------------------------------------


def waiting_customers() -> list[dict]:
    """Longest wait first. Customers who asked not to be called are skipped."""
    return query(
        "SELECT w.*, c.name AS customer FROM waiting_list w JOIN customers c ON c.id = w.customer_id "
        "WHERE w.status = 'waiting' AND NOT c.do_not_call ORDER BY w.waiting_since, w.id"
    )


def offer_slot(waiting: dict, technician_id: str, day: date, slot: str, reason: str) -> str | None:
    """Turn a waiting entry into an offered visit. All or nothing. Returns the visit id."""
    visit_id = f"{waiting['id']}-{technician_id}-{slot[:2]}"  # same offer twice = same id
    with pool().connection() as conn:
        try:
            with conn.transaction():
                conn.execute(
                    "INSERT INTO visits (id, customer_id, appliance, problem, source, status) "
                    "VALUES (%s, %s, %s, %s, 'waiting_list', 'offered')",
                    (visit_id, waiting["customer_id"], waiting["appliance"], waiting["problem"]),
                )
                conn.execute(
                    "INSERT INTO schedule (visit_id, technician_id, service_date, slot, status, "
                    "reason) VALUES (%s, %s, %s, %s, 'offered', %s)",
                    (visit_id, technician_id, day, slot, reason),
                )
                conn.execute(
                    "UPDATE waiting_list SET status = 'offered', visit_id = %s WHERE id = %s",
                    (visit_id, waiting["id"]),
                )
            return visit_id
        except UniqueViolation:
            return None


def set_waiting(status: str, *, visit_id: str | None = None, waiting_id: str | None = None) -> None:
    query(
        "UPDATE waiting_list SET status = %s WHERE visit_id = %s OR id = %s",
        status, visit_id, waiting_id,
    )  # fmt: skip
