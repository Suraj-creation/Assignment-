"""The 8 test cases of the assignment, plus variants."""

import pytest

from repair_agent import postgres as pg
from repair_agent.scenarios import load_cases, run_case


@pytest.mark.parametrize("case", load_cases(), ids=lambda c: f"case_{c['id']}")
def test_case(case):
    result = run_case(case)
    assert {key: result[key] for key in case["expect"]} == case["expect"]
    # Every call left a transcript, and every decision has a one-line reason.
    assert len(result["calls"]) == len(case["calls"])
    assert all(d["reason"] and "\n" not in d["reason"] for d in result["decisions"])


def by_id(case_id):
    return next(c for c in load_cases() if c["id"] == case_id)


def spoken(result):
    return " ".join(t["text"] for c in result["calls"] for t in c["transcript"] if t["speaker"] == "agent")


def test_wrong_key_and_no_answer_are_saved():
    wrong = run_case(by_id("1"))
    assert (wrong["responses"][0]["key_pressed"], wrong["responses"][0]["meaning"]) == ("7", "wrong_key")
    assert [r["meaning"] for r in run_case(by_id("2"))["responses"]] == ["no_answer"] * 3


def test_full_slot_is_refused_and_real_times_are_offered():
    result = run_case(by_id("5"))
    assert "2 to 4 PM is already full" in spoken(result)
    assert (result["visit"]["service_date"], result["visit"]["slot"]) == ("2026-12-30", "11-13")


def test_burning_smell_gets_safety_advice_and_an_urgent_case():
    result = run_case(by_id("6"))
    assert "switch it off" in spoken(result) and "112" in spoken(result)
    assert result["decisions"][0]["human"]["urgency"] == "high"


def test_repair_cost_is_not_invented():
    said = spoken(run_case(by_id("7")))
    assert "₹299" in said and "a colleague will call you back" in said
    assert said.count("₹") == 1


def test_do_not_call_blocks_the_next_call():
    result = run_case(by_id("8"))
    assert pg.query("SELECT do_not_call FROM customers WHERE id = 'C08'")[0]["do_not_call"]
    assert result["calls"][1]["transcript"] == []  # second call: nothing was said, nobody was rung
