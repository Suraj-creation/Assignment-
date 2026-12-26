"""The database itself must refuse a double booking."""

from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest

from repair_agent import postgres as pg


def test_direct_double_booking_is_refused_by_the_constraint(fresh):
    pg.release_slot("V02")
    with pytest.raises(psycopg.errors.UniqueViolation, match="one_visit_per_technician_slot"):
        pg.query(
            "INSERT INTO schedule (visit_id, technician_id, service_date, slot) VALUES ('V02', 'T1', %s, '09-11')",
            fresh,
        )


def test_ten_customers_race_for_one_slot_and_one_wins(fresh):
    def grab(n):
        return pg.take_slot(f"V{n:02}", "T1", "2026-12-30", "09-11", "confirmed", "race")

    with ThreadPoolExecutor(10) as threads:
        wins = list(threads.map(grab, range(1, 11)))
    assert wins.count(True) == 1
    assert len(pg.query("SELECT 1 FROM schedule WHERE service_date = '2026-12-30'")) == 1
    # The nine who lost still have the slot they came with.
    assert len(pg.query("SELECT 1 FROM schedule WHERE service_date = %s", fresh)) == 9


def test_technician_cannot_be_booked_outside_working_slots(fresh):
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        pg.take_slot("V05", "T2", "2026-12-30", "16-18", "confirmed", "T2 does not work then")


def test_open_slots_respect_skill_and_bookings(fresh):
    assert pg.open_slots("air conditioner", fresh, fresh) == []
    assert {s["technician_id"] for s in pg.open_slots("geyser", fresh, fresh.replace(day=30))} == {"T2"}


def test_same_webhook_twice_saves_one_response(fresh):
    visit = pg.get_visit("V01")
    for _ in range(2):
        pg.save_response("call", 1, visit, 1, "key", "7", "wrong_key")
    assert len(pg.query("SELECT 1 FROM call_responses")) == 1
