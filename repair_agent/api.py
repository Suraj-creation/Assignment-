"""HTTP API and staff console."""

import logging
import secrets
import threading
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel, Field

from . import calls, day, mongo, phone, setup
from . import postgres as pg
from .config import settings

log = logging.getLogger("repair_agent.api")
day_lock = threading.Lock()  # one run of the day at a time
last_error: dict[str, str] = {}


def staff_only(
    request: Request,
    login: Annotated[HTTPBasicCredentials, Depends(HTTPBasic())],
    x_requested_with: Annotated[str | None, Header()] = None,
) -> None:
    s = settings()
    right = secrets.compare_digest(login.username.encode(), s.ops_user.encode())
    right &= secrets.compare_digest(login.password.encode(), s.ops_password.encode())
    if not right or not s.ops_password:  # no password configured means nobody gets in
        raise HTTPException(401, "Wrong login", headers={"WWW-Authenticate": "Basic"})
    # Browsers send Basic logins on cross-site form posts too, but cannot add this header there.
    if request.method != "GET" and not x_requested_with:
        raise HTTPException(403, "Missing X-Requested-With header")


app = FastAPI(title="Repair visit voice agent")
app.include_router(phone.router)
staff = APIRouter(dependencies=[Depends(staff_only)])


@app.exception_handler(ValueError)
def bad_request(_: Request, error: ValueError):
    return JSONResponse({"detail": str(error)}, status_code=400)


@app.get("/health")
def health():
    pg.query("SELECT 1")
    mongo.db().command("ping")
    return {"status": "ok"}


@staff.get("/")
def console():
    return FileResponse(Path(__file__).parent / "static" / "index.html")


@staff.get("/api/day")
def overview():
    """Everything the console shows."""
    service_day = settings().day()
    transcripts = mongo.db().call_transcripts.find(
        {}, {"customer": 1, "visit_id": 1, "attempt": 1, "outcome": 1, "purpose": 1, "saved_at": 1}
    )
    scripts = calls.customer_scripts()
    return {
        "day": service_day,
        "mode": settings().llm_mode,
        "running": day_lock.locked(),
        "waiting_for_human": day.waiting_for_human(service_day),
        "error": last_error.get("day"),
        "schedule": pg.schedule_for(service_day),
        "technicians": pg.query("SELECT name, skills FROM technicians ORDER BY name"),
        "waiting": pg.query(
            "SELECT c.name AS customer, w.appliance, w.problem, w.preferred_slots, w.status "
            "FROM waiting_list w JOIN customers c ON c.id = w.customer_id "
            "ORDER BY w.waiting_since, w.id"
        ),
        "to_call": [
            {k: v[k] for k in ("id", "customer", "appliance", "slot", "language")}
            # The scripted customer's lines: the console offers them as quick replies.
            | {"suggest": scripts.get(v["id"], [["no_answer"]])[0]}
            for v in map(pg.get_visit, pg.visits_to_confirm(service_day))
        ],
        "cases": mongo.human_cases(),
        "calls": list(transcripts.sort("saved_at", 1)),
        "decisions": list(
            mongo.db().decision_logs.find({}, {"action": 1, "reason": 1, "customer": 1,
                                               "visit_id": 1}).sort("created_at", 1)
        ),
    }  # fmt: skip


def _in_background(work) -> None:
    """Runs take longer than a request should. The console polls /api/day for progress."""
    if not day_lock.acquire(blocking=False):
        raise HTTPException(409, "The day is already being processed")

    def run():
        last_error.pop("day", None)
        try:
            work()
        except Exception as error:
            log.exception("day run failed")
            last_error["day"] = str(error)
        finally:
            day_lock.release()

    threading.Thread(target=run, daemon=True).start()


@staff.post("/api/day/run", status_code=202)
def run_day():
    service_day = settings().day()
    if day.waiting_for_human(service_day):
        raise ValueError("Resolve the open cases first")
    _in_background(lambda: day.run_day(service_day))
    return {"started": True}


@staff.post("/api/day/reset")
def reset():
    if not day_lock.acquire(blocking=False):
        raise HTTPException(409, "The day is being processed")
    try:
        setup.reset_all()
    finally:
        day_lock.release()
    return {"reset": True}


class Answer(BaseModel):
    action: Literal["confirm", "move", "release", "close"]
    note: str = Field("", max_length=500)
    day: str = ""
    slot: str = ""


@staff.post("/api/cases/{case_id}/resolve", status_code=202)
def resolve(case_id: str, answer: Answer):
    from .decision import check_answer

    full = {"case_id": case_id, **answer.model_dump()}
    check_answer(**full)
    _in_background(lambda: day.resolve(settings().day(), full))
    return {"started": True}


@staff.get("/api/calls/{call_id}")
def transcript(call_id: str):
    document = mongo.db().call_transcripts.find_one({"_id": call_id})
    if not document:
        raise HTTPException(404, "No such call")
    responses = pg.query(
        "SELECT turn, kind, key_pressed, meaning FROM call_responses WHERE call_id = %s ORDER BY turn",
        call_id,
    )
    return document | {"responses": responses}


class NewCall(BaseModel):
    visit_id: str


@staff.post("/api/calls")
def start_call(new: NewCall):
    call = calls.new_live_call(new.visit_id)
    turn = calls.after_live_turn(calls.start_call(call))
    return turn | {"language": calls.call_language(call.call_id)}


class CustomerAction(BaseModel):
    kind: Literal["key", "speech", "silence", "hangup", "no_answer"]
    text: str = Field("", max_length=1000)


@staff.post("/api/calls/{call_id}/reply")
def reply(call_id: str, action: CustomerAction):
    turn = calls.continue_live_call(call_id, action.kind, action.text.strip())
    return turn | {"language": calls.call_language(call_id)}


app.include_router(staff)
