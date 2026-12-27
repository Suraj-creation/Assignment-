"""Runs one call graph, whatever is on the other end: a script, a web page or a phone."""

import contextvars
import json
import logging
from functools import lru_cache

from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.types import Command
from langsmith import traceable

from . import decision, mongo
from . import postgres as pg
from .config import ROOT, settings
from .conversation import build_call_graph
from .domain import CallRequest, slot_label
from .phrases import phrase

log = logging.getLogger("repair_agent.calls")


@lru_cache
def call_graph():
    return build_call_graph(PostgresSaver(pg.pool()))


def _config(call_id: str) -> dict:
    # thread_id finds the paused call again; LangSmith also uses it to group the turns.
    return {"configurable": {"thread_id": call_id}, "run_name": "call_turn",
            "metadata": {"thread_id": call_id}, "recursion_limit": 50}  # fmt: skip


def start_call(request: CallRequest) -> dict:
    """Begin a call. Returns {"say", "done", "outcome"}."""
    call_graph().checkpointer.delete_thread(request.call_id)  # a repeated call starts clean
    call_graph().invoke(
        {"request": request.model_dump(), "service_date": settings().day().isoformat()},
        _config(request.call_id),
    )
    return _turn(request.call_id)


def reply_to_call(call_id: str, kind: str, text: str = "") -> dict:
    """Continue a paused call with what the customer did."""
    if not is_waiting(call_id):
        raise ValueError(f"Call {call_id} does not exist or has ended")
    call_graph().invoke(Command(resume={"kind": kind, "text": text}), _config(call_id))
    return _turn(call_id)


def is_waiting(call_id: str) -> bool:
    """True while the call is waiting for the customer."""
    return bool(call_graph().get_state(_config(call_id)).next)


def call_language(call_id: str) -> str:
    return call_graph().get_state(_config(call_id)).values.get("language", "en")


def _turn(call_id: str) -> dict:
    snapshot = call_graph().get_state(_config(call_id))
    values = snapshot.values
    return {
        "call_id": call_id,
        "say": values.get("say", ""),
        "done": not snapshot.next,
        "outcome": values.get("outcome"),
        # For the staff console: the JSON for the latest speech, and who is handling the call.
        "understood": values.get("reply"),
        "agent": _speaking(values),
    }


def _speaking(values: dict) -> str:
    """Which part of the call graph produced the latest words."""
    if values.get("outcome") in ("urgent", "wants_human"):
        return "handoff"
    if (values.get("reply") or {}).get("question"):
        return "faq"
    return "detail" if values.get("choice") else "calling"


def finish_call(call_id: str, error: Exception | None = None) -> dict:
    """Store the transcript and extracted JSON, and return the result the decision agent needs."""
    state = call_graph().get_state(_config(call_id)).values
    request, visit = state["request"], pg.get_visit(state["request"]["visit_id"])
    transcript = state["transcript"] if "transcript" in state else []
    if error:
        apology = phrase("technical", state["language"])
        transcript = [*transcript, {"speaker": "agent", "text": apology}]
    result = {
        "call_id": call_id,
        "visit_id": visit["id"],
        "customer": visit["customer"],
        "purpose": request["purpose"],
        "attempt": request["attempt"],
        "outcome": "system_error" if error else state["outcome"],
        "note": type(error).__name__ if error else state["note"],
        "confirmed_first": state["choice"] == "confirm",
        "gave_up_slot": state["gave_up_slot"],
        "open_questions": state.get("open_questions", []),
        "slot_label": slot_label(visit["service_date"], visit["slot"]) if visit["slot"] else "",
    }
    mongo.save_transcript(
        {
            "_id": call_id,
            "visit_id": visit["id"],
            "customer": visit["customer"],
            "purpose": request["purpose"],
            "attempt": request["attempt"],
            "language": state["language"],
            "transcript": transcript,
            "extracted_replies": state.get("extracted", []),
            "extracted_json": {
                "appliance": visit["appliance"],
                "problem": visit["problem"],
                "landmark": visit["landmark"],
                "service_date": visit["service_date"],
                "slot": visit["slot"],
                "slot_agreed": state["slot_settled"],
                "choice": state["choice"],
            },
            "outcome": result["outcome"],
            "note": str(error) if error else state["note"],
        }
    )
    # Danger and failures reach a person when the call ends, not after the whole round of calls.
    if result["outcome"] in ("urgent", "system_error"):
        decision.log_call_decision(result, decision.decide(result))
    log.info("call %s ended: %s", call_id, result["outcome"])
    return result


# --- Live customers (web console or phone) ---------------------------------------------------


def new_live_call(visit_id: str) -> CallRequest:
    visit = pg.get_visit(visit_id)
    if visit is None or visit["slot"] is None:
        raise ValueError(f"No visit {visit_id} with a booked slot")
    attempt = mongo.db().call_transcripts.count_documents({"visit_id": visit_id}) + 1
    purpose = "waitlist_offer" if visit["status"] == "offered" else "confirm"
    return CallRequest(
        call_id=f"{visit_id}-live-{attempt}", visit_id=visit_id, purpose=purpose, attempt=attempt
    )


def after_live_turn(turn: dict) -> dict:
    """When a live call ends, decide on it at once. Freed slots are filled by the next day run."""
    if turn["done"]:
        decision.settle_call(finish_call(turn["call_id"]))
    return turn


def continue_live_call(call_id: str, kind: str, text: str = "") -> dict:
    """reply_to_call for real people: on failure they hear an apology instead of silence."""
    try:
        return after_live_turn(reply_to_call(call_id, kind, text))
    except ValueError:
        raise
    except Exception as error:
        log.exception("live call %s failed", call_id)
        apology = phrase("technical", call_language(call_id))
        decision.settle_call(finish_call(call_id, error))
        call_graph().checkpointer.delete_thread(call_id)  # nothing may resume a failed call
        return {"call_id": call_id, "say": apology, "done": True, "outcome": "system_error"}


# --- Simulated customers -------------------------------------------------------------------


@lru_cache
def customer_scripts() -> dict[str, list[list[str]]]:
    return json.loads((ROOT / "data" / "customer_scripts.json").read_text(encoding="utf-8"))


def parse_action(line: str) -> tuple[str, str]:
    """'key:7' -> ("key", "7"); 'no_answer' -> ("no_answer", ""); anything else is speech."""
    if line.startswith("key:"):
        return "key", line[4:]
    if line in ("no_answer", "silence", "hangup"):
        return line, ""
    return "speech", line


@traceable(name="repair_call")
def _talk(request: CallRequest, script: list[str]) -> dict:
    """One scripted customer, in one LangSmith trace. An error here makes that trace fail."""
    turn = start_call(request)
    lines = iter(script)
    while not turn["done"]:
        turn = reply_to_call(request.call_id, *parse_action(next(lines, "hangup")))
    return turn


def simulate_call(request: CallRequest, script: list[str] | None = None) -> dict:
    """Call a scripted customer. Never raises: a broken call becomes a case for a human."""
    if script is None:
        attempts = customer_scripts().get(request.visit_id, [["no_answer"]])
        script = attempts[min(request.attempt, len(attempts)) - 1]
    error = None
    try:
        # A fresh context keeps this call separate from any graph that is running us, so its
        # interrupt() pauses the call and not the whole day, and it gets its own trace.
        contextvars.Context().run(_talk, request, script)
    except Exception as e:
        log.exception("call %s failed", request.call_id)
        error = e
    return finish_call(request.call_id, error)
