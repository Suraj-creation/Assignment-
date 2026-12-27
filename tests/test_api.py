"""Staff API and Twilio webhooks."""

import time

import pytest
from fastapi.testclient import TestClient
from twilio.request_validator import RequestValidator

from repair_agent import calls, mongo
from repair_agent import postgres as pg
from repair_agent.api import app

client = TestClient(app)
STAFF = {"auth": ("ops", "test-password"), "headers": {"X-Requested-With": "console"}}


def wait_until_idle():
    for _ in range(200):
        overview = client.get("/api/day", **STAFF).json()
        if not overview["running"]:
            return overview
        time.sleep(0.1)
    raise AssertionError("still running")


def test_login_and_header_are_required(fresh):
    assert client.get("/api/day").status_code == 401
    assert client.get("/api/day", auth=("ops", "wrong")).status_code == 401
    assert client.post("/api/day/reset", auth=("ops", "test-password")).status_code == 403
    assert client.get("/health").json() == {"status": "ok"}


def test_talk_to_the_agent_then_run_the_day(fresh):
    turn = client.post("/api/calls", json={"visit_id": "V10"}, **STAFF).json()
    assert turn["language"] == "hi" and not turn["done"]
    url = f"/api/calls/{turn['call_id']}/reply"
    turn = client.post(url, json={"kind": "key", "text": "2"}, **STAFF).json()
    assert turn["done"] and turn["outcome"] == "cancelled"
    assert client.post(url, json={"kind": "key", "text": "2"}, **STAFF).status_code == 400
    assert client.get(f"/api/calls/{turn['call_id']}", **STAFF).json()["outcome"] == "cancelled"

    assert client.post("/api/day/run", **STAFF).status_code == 202
    overview = wait_until_idle()
    assert overview["error"] is None and overview["waiting_for_human"]
    assert "V10-1" not in [c["_id"] for c in overview["calls"]]  # already called live
    case = next(c for c in overview["cases"] if c["visit_id"] == "V08")
    bad = client.post(f"/api/cases/{case['_id']}/resolve", json={"action": "close"}, **STAFF)
    assert bad.status_code == 400 and "on hold" in bad.json()["detail"]
    good = client.post(f"/api/cases/{case['_id']}/resolve", json={"action": "confirm"}, **STAFF)
    assert good.status_code == 202
    assert case["_id"] not in [c["_id"] for c in wait_until_idle()["cases"]]


def test_console_data(fresh):
    overview = client.get("/api/day", **STAFF).json()
    assert overview["mode"] == "replay" and len(overview["waiting"]) == 4
    assert [t["name"] for t in overview["technicians"]] == ["Anita Desai", "Imran Sheikh", "Ravi Kumar"]
    first = overview["to_call"][0]
    assert first["id"] == "V01" and first["suggest"][0] == "key:7"

    turn = client.post("/api/calls", json={"visit_id": "V01"}, **STAFF).json()
    assert turn["agent"] == "calling" and turn["understood"] is None
    url = f"/api/calls/{turn['call_id']}/reply"
    client.post(url, json={"kind": "key", "text": "7"}, **STAFF)
    turn = client.post(url, json={"kind": "key", "text": "1"}, **STAFF).json()
    assert turn["agent"] == "detail"
    turn = client.post(url, json={"kind": "speech", "text": first["suggest"][2]}, **STAFF).json()
    assert turn["understood"]["intent"] == "give_details" and turn["understood"]["problem"]
    client.post(url, json={"kind": "hangup"}, **STAFF)
    saved = client.get(f"/api/calls/{turn['call_id']}", **STAFF).json()["responses"]
    assert [r["meaning"] for r in saved] == ["wrong_key", "confirm", "give_details", "hangup"]


def twilio(path, **form):
    signature = RequestValidator("test-token").compute_signature(f"https://example.test{path}", form)
    return client.post(path, data=form, headers={"X-Twilio-Signature": signature})


def test_phone_call_by_webhooks(fresh):
    call_id = calls.new_live_call("V02").call_id
    query = "?visit_id=V02&attempt=1&purpose=confirm"
    assert client.post(f"/twilio/answered/{call_id}{query}").status_code == 403  # unsigned

    first = twilio(f"/twilio/answered/{call_id}{query}", CallStatus="in-progress").text
    assert "<Gather" in first and "Press 1 to confirm" in first
    assert "7 is not one of the choices" in twilio(f"/twilio/reply/{call_id}", Digits="7").text
    assert "<Hangup" in twilio(f"/twilio/reply/{call_id}", Digits="2").text
    twilio(f"/twilio/status/{call_id}{query}", CallStatus="completed")
    assert pg.get_visit("V02")["status"] == "cancelled"


@pytest.mark.parametrize(("status", "outcome"), [("no-answer", "no_answer"), ("busy", "no_answer")])
def test_phone_not_answered(fresh, status, outcome):
    call_id = calls.new_live_call("V02").call_id
    twilio(f"/twilio/status/{call_id}?visit_id=V02&attempt=1&purpose=confirm", CallStatus=status)
    assert mongo.db().call_transcripts.find_one({"_id": call_id})["outcome"] == outcome
