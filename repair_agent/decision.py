"""Decision agent: plain rules that turn each call outcome into an action with a one-line reason.

Rules, not a model: the same calls must always give the same schedule, and every line here can be
checked by reading it. The model's work (understanding speech) is finished before this point.
"""

from datetime import date

from . import mongo
from . import postgres as pg
from .config import settings
from .domain import CallRequest, Decision, HumanCase, slot_label
from .guards import is_hazard


def decide(result: dict) -> Decision:
    """What to do about one finished call. Pure function: no database, easy to test."""
    if result["purpose"] == "waitlist_offer":
        return _decide_offer(result)
    outcome, note = result["outcome"], result["note"]
    max_attempts = settings().max_call_attempts

    if outcome == "confirmed":
        return Decision(
            action="dispatch", visit_status="confirmed", slot="confirm",
            reason="Customer confirmed the visit" + (f" ({note})." if note else "."),
        )  # fmt: skip
    if outcome == "rescheduled":
        return Decision(
            action="reschedule", visit_status="rescheduled", slot="confirm",
            reason=f"Customer chose {result['slot_label']}; the old slot is free again.",
        )  # fmt: skip
    if outcome == "cancelled":
        return Decision(
            action="cancel", visit_status="cancelled", slot="release",
            reason="Customer cancelled, so the slot is free for the waiting list.",
        )  # fmt: skip
    if outcome in ("no_answer", "call_later") and result["attempt"] < max_attempts:
        why = "No answer" if outcome == "no_answer" else "Customer was busy"
        return Decision(
            action="call_again",
            reason=f"{why} on attempt {result['attempt']} of {max_attempts}.",
        )
    if outcome == "do_not_call" and result["confirmed_first"]:
        return Decision(
            action="dispatch", visit_status="confirmed", slot="confirm",
            reason="Customer confirmed first, then asked for no more calls; number is blocked.",
        )  # fmt: skip
    if outcome in ("not_home", "unclear") and result["gave_up_slot"]:
        why = {
            "not_home": "Customer will not be home and gave no new time",
            "unclear": f"Customer wants another time but gave no exact one ({note})",
        }[outcome]
        return Decision(
            action="release_and_hand_off", visit_status="needs_human", slot="release",
            reason=f"{why}; slot freed, staff to agree a new one.",
            human=HumanCase(code="needs_new_time", blocking=False),
        )  # fmt: skip

    # Everything else: keep the slot, but nobody travels until a person decides.
    code, urgency, reason = {
        "urgent": ("safety_hazard", "high", f'Danger reported: "{note}".'),
        "no_answer": ("no_answer", "normal", f"No answer after {max_attempts} calls, home may be locked."),
        "call_later": ("no_answer", "normal", f"Customer was busy on all {max_attempts} calls."),
        "wrong_key": ("wrong_key", "normal", f"No valid choice after repeated wrong keys ({note})."),
        "unclear": ("unclear_reply", "normal", f"Customer's wish is not clear ({note})."),
        "do_not_call": ("do_not_call", "normal", "Wants no more calls, not confirmed; settle in writing."),
        "suppressed": ("do_not_call", "normal", "Not called: customer had asked for no more calls."),
        "wants_human": ("wants_human", "normal", "Customer asked to speak to a person."),
        "system_error": ("system_error", "high", f"Call failed for a technical reason ({note})."),
    }[outcome]  # fmt: skip
    return Decision(
        action="hold_for_human", visit_status="needs_human", slot="hold", reason=reason,
        human=HumanCase(code=code, urgency=urgency),
    )  # fmt: skip


def _decide_offer(result: dict) -> Decision:
    outcome = result["outcome"]
    if outcome in ("confirmed", "rescheduled"):
        return Decision(
            action="fill_from_waiting_list", visit_status="confirmed", slot="confirm",
            reason=f"Waiting-list customer accepted {result['slot_label']}.",
        )  # fmt: skip
    if outcome == "urgent":
        return Decision(
            action="hold_for_human", visit_status="needs_human", slot="hold",
            reason=f'Danger reported: "{result["note"]}".',
            human=HumanCase(code="safety_hazard", urgency="high"),
        )  # fmt: skip
    human = None
    if outcome in ("wants_human", "system_error"):
        human = HumanCase(code=outcome, blocking=False)
    return Decision(
        action="pass_slot_on", visit_status="declined", slot="release", human=human,
        reason=f"Waiting-list offer not taken ({outcome.replace('_', ' ')}); slot goes to the next one.",
    )  # fmt: skip


def log_call_decision(result: dict, decision: Decision) -> None:
    mongo.log_decision(
        log_id=f"{result['call_id']}:decision",
        visit={"id": result["visit_id"], "customer": result["customer"]},
        agent="decision_agent",
        action=decision.action,
        reason=decision.reason,
        human=decision.human.model_dump() if decision.human else None,
        call_id=result["call_id"],
    )


def settle_call(result: dict) -> Decision:
    """Decide, change the schedule, write the log. Safe to repeat for the same call."""
    decision = decide(result)
    visit_id = result["visit_id"]
    if decision.visit_status:
        pg.set_visit(visit_id, decision.visit_status)
    if decision.slot == "release":
        pg.release_slot(visit_id)
    elif decision.slot in ("confirm", "hold"):
        status = {"confirm": "confirmed", "hold": "held"}[decision.slot]
        pg.set_slot_status(visit_id, status, decision.reason)
    if result["purpose"] == "waitlist_offer":
        outcome = result["outcome"]
        status = {"confirm": "scheduled", "hold": "needs_human"}.get(decision.slot, "waiting")
        if outcome in ("wants_human", "do_not_call"):
            status = "needs_human" if outcome == "wants_human" else "declined"
        pg.set_waiting(status, visit_id=visit_id)
    log_call_decision(result, decision)
    _log_loose_ends(result)
    return decision


def _log_loose_ends(result: dict) -> None:
    """Things a person should follow up although the visit itself is decided."""
    visit = {"id": result["visit_id"], "customer": result["customer"]}
    loose_ends = []
    if result["open_questions"]:
        questions = "; ".join(result["open_questions"])
        loose_ends.append(("unanswered_question", f"Not fully answered by the FAQ: {questions}"))
    if result["outcome"] in ("confirmed", "rescheduled") and "not given" in result["note"]:
        loose_ends.append(("missing_details", f"Technician needs more detail: {result['note']}."))
    for code, reason in loose_ends:
        mongo.log_decision(
            log_id=f"{result['call_id']}:{code}",
            visit=visit,
            agent="decision_agent",
            action="ask_staff_to_follow_up",
            reason=reason,
            human=HumanCase(code=code, blocking=False).model_dump(),
            call_id=result["call_id"],
        )


# --- Waiting list --------------------------------------------------------------------------


def _open_today(appliance: str, day: date, windows: list[str]) -> dict | None:
    slots = pg.open_slots(appliance, day, day, windows)
    return slots[0] if slots else None


def offer_open_slots(day: date, already_offered: list[str]) -> list[tuple[str, CallRequest]]:
    """Match free slots to waiting customers: longest wait first, right skill, a time they want.

    Each match is reserved as 'offered' and then called, because an unconfirmed waiting customer
    could just as well have a locked home. Returns (waiting id, call to make) pairs."""
    offers = []
    for waiting in pg.waiting_customers():
        if waiting["id"] in already_offered:
            continue
        subject = {"id": None, "customer": waiting["customer"]}
        if is_hazard(waiting["problem"]):
            pg.set_waiting("needs_human", waiting_id=waiting["id"])
            mongo.log_decision(
                log_id=f"{waiting['id']}:hazard", visit=subject, agent="decision_agent",
                action="hand_off_to_human", reason=f'Danger reported: "{waiting["problem"]}".',
                human=HumanCase(code="safety_hazard", urgency="high", blocking=False).model_dump(),
            )  # fmt: skip
            continue
        slot = _open_today(waiting["appliance"], day, waiting["preferred_slots"])
        if not slot:
            continue
        days = (day - waiting["waiting_since"].date()).days
        reason = (
            f"Next on the waiting list ({days} day{'s' * (days != 1)}) who needs "
            f"{waiting['appliance']} repair and wants {slot['slot']}."
        )
        visit_id = pg.offer_slot(waiting, slot["technician_id"], day, slot["slot"], reason)
        if visit_id is None:
            continue
        mongo.log_decision(
            log_id=f"{visit_id}:offer", visit=subject | {"id": visit_id},
            agent="decision_agent", action="offer_slot", reason=reason,
        )  # fmt: skip
        call = CallRequest(call_id=f"{visit_id}-1", visit_id=visit_id, purpose="waitlist_offer")
        offers.append((waiting["id"], call))
    return offers


def explain_open_slots(day: date) -> None:
    """A slot that stays empty also gets its one-line reason."""
    for slot in pg.schedule_for(day):
        if slot["slot_status"] == "open":
            mongo.log_decision(
                log_id=f"{day}:{slot['technician']}:{slot['slot']}:open",
                visit={"id": None, "customer": None},
                agent="decision_agent",
                action="leave_slot_open",
                reason=f"{slot['technician']} {slot['slot']}: no waiting customer left who fits "
                "this skill and time.",
            )


# --- Human decisions -----------------------------------------------------------------------


def check_answer(
    case_id: str, action: str, note: str = "", day: str = "", slot: str = ""
) -> tuple[dict, dict | None]:
    """Raise ValueError if this answer cannot be carried out. Returns the case and its visit."""
    case = next((c for c in mongo.human_cases() if c["_id"] == case_id), None)
    if case is None:
        raise ValueError(f"No open case {case_id}")
    visit = pg.get_visit(case["visit_id"]) if case["visit_id"] else None
    if action not in ("confirm", "move", "release", "close"):
        raise ValueError(f"Unknown action {action}")
    if action != "close" and visit is None:
        raise ValueError("This case has no visit; use close")
    if action == "close" and case["human"]["blocking"]:
        raise ValueError("The slot is on hold; choose confirm, move or release")
    if action == "confirm" and not visit["slot"]:
        raise ValueError("This visit has no slot; use move")
    if action == "move":
        if not (day and slot):
            raise ValueError("move needs a day and a slot")
        wanted = date.fromisoformat(day)
        if not pg.open_slots(visit["appliance"], wanted, wanted, [slot]):
            raise ValueError(f"No suitable technician is free on {slot_label(day, slot)}")
    return case, visit


def resolve_case(case_id: str, action: str, note: str = "", day: str = "", slot: str = "") -> dict:
    """Apply what a person decided. Raises ValueError if it cannot be done.

    confirm: keep the held slot. move: book another slot. release: cancel and free the slot.
    close: nothing to change, for example a question that was answered."""
    _, visit = check_answer(case_id, action, note, day, slot)
    if action == "confirm":
        pg.set_slot_status(visit["id"], "confirmed", f"Confirmed by staff. {note}".strip())
        pg.set_visit(visit["id"], "confirmed")
    elif action == "move":
        reason = f"Moved by staff. {note}".strip()
        if not pg.book_first_free(visit["id"], visit["appliance"], day, slot, reason):
            raise ValueError("That slot was taken a moment ago")
        pg.set_visit(visit["id"], "rescheduled")
    elif action == "release":
        pg.release_slot(visit["id"])
        pg.set_visit(visit["id"], "cancelled")
    if visit and visit["source"] == "waiting_list" and action != "close":
        pg.set_waiting("declined" if action == "release" else "scheduled", visit_id=visit["id"])
    return mongo.close_case(case_id, {"action": action, "note": note, "day": day, "slot": slot})
