"""The whole day: calls, decisions, waiting list, human review and recovery."""

import pytest

from repair_agent import calls, day, decision, mongo
from repair_agent import postgres as pg


def slots(service_day):
    return {
        (r["technician"].split()[0], r["slot"]): (r["visit"], r["slot_status"])
        for r in pg.schedule_for(service_day)
    }


def test_full_day(fresh):
    assert day.run_day(fresh)["waiting_for_human"]
    assert slots(fresh) == {
        ("Ravi", "09-11"): ("V01", "confirmed"),
        ("Ravi", "11-13"): ("V02", "held"),  # never answered
        ("Ravi", "14-16"): ("W1-T1-14", "confirmed"),  # V03 not home -> waiting list
        ("Ravi", "16-18"): ("V04", "confirmed"),
        ("Anita", "09-11"): ("W2-T2-09", "confirmed"),  # V05 moved to the next day
        ("Anita", "11-13"): ("V06", "held"),  # burning smell
        ("Anita", "14-16"): ("V07", "confirmed"),
        ("Imran", "11-13"): (None, "open"),  # V09 too vague; nobody waiting fits
        ("Imran", "14-16"): ("V08", "held"),  # do not call again
        ("Imran", "16-18"): ("W4-T3-16", "confirmed"),  # V10 cancelled; W3 did not answer
    }
    assert mongo.human_cases()[0]["visit_id"] == "V06"  # urgent first

    with pytest.raises(ValueError, match="waiting for human review"):
        day.run_day(fresh)

    # An impossible answer changes nothing and leaves the run paused.
    with pytest.raises(ValueError, match="No suitable technician"):
        day.resolve(
            fresh, {"case_id": "V06-1:decision", "action": "move", "day": "2026-12-29", "slot": "14-16"}
        )
    assert day.waiting_for_human(fresh)

    # Staff decide the three held visits; the day finishes after the last one.
    day.resolve(fresh, {"case_id": "V06-1:decision", "action": "confirm"})
    day.resolve(fresh, {"case_id": "V08-1:decision", "action": "confirm"})
    done = day.resolve(
        fresh, {"case_id": "V02-3:decision", "action": "move", "day": "2026-12-30", "slot": "11-13"}
    )
    assert not done["waiting_for_human"]
    assert slots(fresh)[("Anita", "11-13")] == ("V06", "confirmed")
    assert slots(fresh)[("Ravi", "11-13")] == (None, "open")
    assert not mongo.human_cases(blocking=True)


def test_slot_released_by_staff_goes_to_the_waiting_list(fresh):
    def caller(request):
        script = ["key:1", "Near the old post office"] if request.visit_id.startswith("W") else ["no_answer"]
        return calls.simulate_call(request, script)

    pg.query("DELETE FROM waiting_list WHERE id <> 'W1'")
    day.run_day(fresh, caller)
    assert slots(fresh)[("Ravi", "14-16")] == ("V03", "held")
    day.resolve(fresh, {"case_id": "V03-3:decision", "action": "release"}, caller)
    assert slots(fresh)[("Ravi", "14-16")] == ("W1-T1-14", "confirmed")


def test_run_continues_after_a_crash_without_calling_twice(fresh):
    made, crash = [], [True]

    def caller(request):
        if request.visit_id == "V05" and crash:
            crash.clear()
            raise KeyboardInterrupt  # the process dies in the middle of the round
        made.append(request.call_id)
        return calls.simulate_call(request, ["key:2"])

    pg.query("DELETE FROM waiting_list")
    with pytest.raises(KeyboardInterrupt):
        day.run_day(fresh, caller)
    day.run_day(fresh, caller)
    assert sorted(made) == sorted(f"V{n:02}-1" for n in range(1, 11))  # each customer once
    assert len(pg.query("SELECT 1 FROM visits WHERE status = 'cancelled'")) == 10


def test_model_outage_keeps_the_slot_and_tells_a_human(fresh, monkeypatch):
    from repair_agent import conversation
    from repair_agent.llm import LLMUnavailable

    def down(*args, **kwargs):
        raise LLMUnavailable("model is down")

    monkeypatch.setattr(conversation, "understand", down)
    request = calls.CallRequest(call_id="V01-1", visit_id="V01")
    result = calls.simulate_call(request, ["key:1", "It is not cooling"])
    decision.settle_call(result)
    assert result["outcome"] == "system_error"
    assert pg.get_visit("V01")["slot_status"] == "held"
    assert mongo.human_cases()[0]["human"] == {"code": "system_error", "urgency": "high", "blocking": True}
    said = mongo.db().call_transcripts.find_one({"_id": "V01-1"})["transcript"][-1]["text"]
    assert "technical problem" in said


def test_waiting_customer_with_a_dangerous_fault_is_not_booked_automatically(fresh):
    pg.query("UPDATE waiting_list SET problem = 'sparks from the plug' WHERE id = 'W1'")
    pg.release_slot("V03")
    offered = decision.offer_open_slots(fresh, [])
    assert "W1" not in [waiting_id for waiting_id, _ in offered]
    assert mongo.human_cases()[0]["human"]["code"] == "safety_hazard"
