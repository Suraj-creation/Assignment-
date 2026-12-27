"""The assignment's test cases, run the same way by pytest and by the report script."""

import json

from . import mongo, setup
from . import postgres as pg
from .calls import simulate_call
from .config import ROOT
from .decision import settle_call
from .domain import CallRequest


def load_cases() -> list[dict]:
    return json.loads((ROOT / "data" / "test_cases.json").read_text(encoding="utf-8"))


def run_case(case: dict) -> dict:
    """Start from fresh mock data, play the scripted calls and report what was saved where."""
    setup.reset_all()
    visit_id = case["visit"]
    for attempt, script in enumerate(case["calls"], 1):
        request = CallRequest(call_id=f"{visit_id}-{attempt}", visit_id=visit_id, attempt=attempt)
        result = simulate_call(request, script)
        action = settle_call(result).action
    visit = pg.get_visit(visit_id)
    return {
        "outcome": result["outcome"],
        "action": action,
        "visit_status": visit["status"],
        "slot": visit["slot_status"],
        "human": [c["human"]["code"] for c in mongo.human_cases()],
        "visit": visit,
        "calls": list(mongo.db().call_transcripts.find().sort("_id")),
        "responses": pg.query(
            "SELECT call_id, turn, kind, key_pressed, meaning FROM call_responses ORDER BY call_id, turn"
        ),
        "decisions": list(mongo.db().decision_logs.find().sort("created_at")),
    }
