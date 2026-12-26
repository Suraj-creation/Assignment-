"""One phone call as a LangGraph: calling agent -> detail agent, with FAQ and human handoff.

`listen` pauses the graph with interrupt() until the customer does something. The text simulator,
the web console and Twilio webhooks all resume the same paused graph, so they share all the logic.
"""

from datetime import date, timedelta
from operator import add
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from . import postgres as pg
from .config import settings
from .domain import CallRequest, CustomerReply, slot_label
from .phrases import phrase
from .rag import answer_question
from .understand import describe_slot, understand


class CallState(TypedDict, total=False):
    request: dict
    service_date: str
    visit: dict
    language: str
    say: str  # what the agent will say next; built up by nodes, spoken by `listen`
    inbound: dict  # latest customer action: {"kind": "key" | "speech" | ..., "text": ...}
    reply: dict | None  # CustomerReply for the latest speech
    choice: str | None  # "confirm" | "reschedule"; None while still at the 1-2-3 menu
    gave_up_slot: bool  # customer clearly does not want the current slot
    not_home: bool
    slot_settled: bool
    options: list[dict]  # times just offered
    pending: str | None  # detail being asked for: "slot" | "problem" | "landmark"
    asked: dict[str, int]
    details: dict
    turn: int
    wrong_keys: int
    misses: int  # silence or not understood, at the menu
    slot_tries: int
    transcript: Annotated[list[dict], add]
    extracted: Annotated[list[dict], add]
    open_questions: Annotated[list[str], add]
    outcome: str | None
    note: str


def _say(state: CallState, name: str, /, **values) -> str:
    values.setdefault("appliance", state["visit"]["appliance"])
    return f"{state.get('say', '')} {phrase(name, state['language'], **values)}".strip()


def _label(state: CallState, slot: dict | None = None) -> str:
    slot = slot or state["visit"]
    return slot_label(slot["service_date"], slot["slot"], state["language"])


def _menu(state: CallState) -> str:
    offer = state["request"]["purpose"] == "waitlist_offer"
    return _say(state, "menu_offer" if offer else "menu")


# --- Calling agent -------------------------------------------------------------------------


def open_call(state: CallState) -> dict:
    """Check consent, greet the customer and read out the menu."""
    request = CallRequest(**state["request"])
    visit = pg.get_visit(request.visit_id)
    start = {
        "visit": visit, "language": visit["language"], "say": "", "choice": None, "options": [],
        "asked": {}, "details": {"problem": None, "landmark": None}, "turn": 0, "wrong_keys": 0,
        "misses": 0, "slot_tries": 0, "outcome": None, "note": "", "pending": None,
        "gave_up_slot": False, "not_home": False, "slot_settled": False, "reply": None,
    }  # fmt: skip
    if visit["do_not_call"]:
        return start | {"outcome": "suppressed", "note": "customer asked not to be called"}
    state = state | start
    greeting = "greet_offer" if request.purpose == "waitlist_offer" else "greet"
    first_name = visit["customer"].split()[0]
    state["say"] = _say(state, greeting, name=first_name, slot=_label(state))
    return start | {"say": _menu(state)}


def listen(state: CallState) -> dict:
    """Speak, then wait. Nothing before interrupt() has side effects: it runs again on resume."""
    inbound = interrupt({"say": state["say"]})
    heard = [] if inbound["kind"] == "no_answer" else [{"speaker": "agent", "text": state["say"]}]
    return {
        "inbound": inbound,
        "reply": None,
        "say": "",
        "turn": state["turn"] + 1,
        "transcript": [
            *heard,
            {"speaker": "customer", "kind": inbound["kind"], "text": inbound.get("text", "")},
        ],
    }


def _save(state: CallState, meaning: str) -> None:
    inbound, request = state["inbound"], state["request"]
    key = inbound.get("text") if inbound["kind"] == "key" else None
    pg.save_response(
        request["call_id"], state["turn"], state["visit"], request["attempt"],
        inbound["kind"], key, meaning,
    )  # fmt: skip


def calling_agent(state: CallState) -> dict:
    """Act on 1 / 2 / 3, spoken choices, wrong keys, silence, hang-up and no answer."""
    s = settings()
    kind, key = state["inbound"]["kind"], state["inbound"].get("text", "")
    offer = state["request"]["purpose"] == "waitlist_offer"

    if kind == "no_answer":
        _save(state, "no_answer")
        return {"outcome": "no_answer", "note": f"attempt {state['request']['attempt']}"}
    if kind == "hangup":
        _save(state, "hangup")
        return _after_hangup(state, offer)

    if kind == "key":
        choices = {"1": "confirm", "2": "cancel"} | ({} if offer else {"3": "reschedule"})
        wanted = choices.get(key, "wrong_key") if state["choice"] is None else "wrong_key"
        _save(state, wanted)
    elif kind == "silence":
        wanted = "silence"
        _save(state, wanted)
    else:
        reply = CustomerReply(**state["reply"])
        wanted = reply.intent
        # "Come sometime after lunch" at the menu is a request for another time.
        if wanted in ("give_details", "unclear") and reply.slot_windows:
            wanted = "reschedule"

    if wanted == "confirm":
        return {
            "choice": "confirm",
            "slot_settled": offer,  # an accepted offer is for this exact slot
            "say": _say(state, "accepted_key" if offer else "confirmed_key"),
        }
    if wanted == "cancel" or (offer and wanted in ("not_home", "reschedule")):
        if offer:
            return {"outcome": "declined", "say": _say(state, "declined")}
        return {"outcome": "cancelled", "gave_up_slot": True, "say": _say(state, "cancelled")}
    if wanted == "reschedule":
        # Pressing 3 gives the old slot up. "After lunch, maybe" does not, until a time is agreed.
        vague = kind == "speech" and reply.slot_windows and not reply.slot_certain
        return {
            "choice": "reschedule",
            "gave_up_slot": not vague,
            "say": _say(state, "reschedule_key"),
        }
    if wanted == "not_home":
        return {"choice": "reschedule"}  # the detail agent handles it from here
    if wanted == "question":
        return {"say": _menu(state)}

    if wanted == "wrong_key":
        wrong_keys = state["wrong_keys"] + 1
        if wrong_keys >= s.max_wrong_keys:
            return {
                "wrong_keys": wrong_keys,
                "outcome": "wrong_key",
                "note": f"last key pressed was {key}",
                "say": _say(state, "wrong_key_end", key=key),
            }
        state = state | {"say": _say(state, "wrong_key", key=key)}
        again = _menu(state) if state["choice"] is None else _repeat_question(state)
        return {"wrong_keys": wrong_keys, "say": again}

    misses = state["misses"] + 1
    if misses >= s.max_wrong_keys:
        return {"misses": misses, "outcome": "unclear", "note": "no clear choice after 3 tries",
                "say": _say(state, "to_human")}  # fmt: skip
    state = state | {"say": _say(state, "not_heard" if kind == "silence" else "not_understood")}
    again = _menu(state) if state["choice"] is None else _repeat_question(state)
    return {"misses": misses, "say": again}


def _after_hangup(state: CallState, offer: bool) -> dict:
    """The last thing the customer clearly said still counts after they hang up."""
    if state["choice"] == "confirm" and not state["options"]:
        return {"outcome": "confirmed", "note": "hung up before giving every detail"}
    if state["slot_settled"]:
        return {"outcome": _booked_outcome(state)}
    if state["not_home"]:
        return {"outcome": "not_home", "note": "hung up without a new time"}
    if offer:
        return {"outcome": "declined", "note": "hung up without accepting"}
    return {"outcome": "unclear", "note": "hung up before choosing a time" if state["choice"]
            else "hung up before choosing"}  # fmt: skip


def _booked_outcome(state: CallState) -> str:
    """'rescheduled' only if the visit really moved from where it was when the call began."""
    now = pg.get_visit(state["visit"]["id"])
    first = state["visit"].get("original") or state["visit"]
    moved = (now["service_date"], now["slot"]) != (first["service_date"], first["slot"])
    return "rescheduled" if moved else "confirmed"


# --- Understanding and FAQ -----------------------------------------------------------------


def understand_reply(state: CallState) -> dict:
    """Speech -> JSON. Consent withdrawal is saved here, before anything else can fail."""
    s = settings()
    agent_said = next(t["text"] for t in reversed(state["transcript"]) if t["speaker"] == "agent")
    reply = understand(
        state["inbound"]["text"],
        today=date.fromisoformat(state["service_date"]) - timedelta(days=1),
        horizon_days=s.booking_horizon_days,
        appliance=state["visit"]["appliance"],
        current_slot=describe_slot(state["visit"]),
        agent_said=agent_said,
        options=state["options"],
        language=state["language"],
    )
    if reply.intent == "do_not_call":
        pg.set_do_not_call(state["visit"]["customer_id"])
    _save(state, "hazard" if reply.hazard else reply.intent)
    details = state["details"] | {
        field: value
        for field in ("problem", "landmark")
        if (value := getattr(reply, field))
    }  # fmt: skip
    pg.save_details(state["visit"]["id"], details["problem"], details["landmark"])
    return {
        "reply": reply.model_dump(),
        "language": _call_language(state, reply),
        "details": details,
        "extracted": [{"text": state["inbound"]["text"], "json": reply.model_dump()}],
    }


def _call_language(state: CallState, reply: CustomerReply) -> str:
    """Follow the customer into Hindi at once, but into English only on a full sentence:
    'haan ok' in a Hindi call must not flip it."""
    if reply.language == "en" and len(state["inbound"]["text"].split()) < 4:
        return state["language"]
    return reply.language


def answer_faq(state: CallState) -> dict:
    """RAG. Anything the FAQ and price list do not fully answer is also passed to a human."""
    question = state["reply"]["question"]
    answer = answer_question(question, state["language"])
    said = f"{state['say']} {answer.answer}".strip()
    if answer.status == "answered":
        return {"say": said}
    state = state | {"say": said}
    key = "faq_partial" if answer.status == "partial" else "faq_unknown"
    return {"say": _say(state, key), "open_questions": [question]}


# --- Detail agent --------------------------------------------------------------------------


def detail_agent(state: CallState) -> dict:
    """Settle the time slot, then collect the problem and landmark, one question at a time."""
    s = settings()
    reply = CustomerReply(**state["reply"]) if state["reply"] else None
    # Work on a copy; only the changed keys are returned.
    new: CallState = dict(state)

    if reply and reply.intent == "not_home":
        new |= {"choice": "reschedule", "not_home": True, "gave_up_slot": True,
                "slot_settled": False}  # fmt: skip
        new["say"] = _say(new, "not_home")
    elif (reply and reply.intent == "reschedule" and state["choice"] == "confirm"
            and (reply.slot_certain or not reply.slot_windows)):  # fmt: skip
        new |= {"choice": "reschedule", "gave_up_slot": True, "slot_settled": False}

    if state["inbound"]["kind"] == "key" and state["options"]:
        _book(new, state["options"][int(state["inbound"]["text"]) - 1])
    elif reply and (reply.slot_windows or (reply.slot_date and reply.intent != "not_home")):
        _settle_slot(new, reply)
    elif reply and state["pending"] == "slot" and reply.intent != "question":
        if new["choice"] == "confirm" and not state["options"]:
            new["slot_settled"] = True  # pressed 1 and named no other time: keep the slot
        elif reply.intent == "confirm" and len(state["options"]) == 1:
            _book(new, state["options"][0])
        elif reply.intent != "not_home" and state["choice"] == new["choice"]:
            new["slot_tries"] += 1

    if new.get("outcome"):
        return _changes(state, new)
    if not new["slot_settled"] and new["slot_tries"] >= s.max_slot_tries:
        new |= {"outcome": "unclear", "note": "no exact time after being asked twice",
                "say": _say(new, "to_human")}  # fmt: skip
        return _changes(state, new)

    if state["turn"] >= s.max_turns and not new["slot_settled"] and new["choice"] == "reschedule":
        new |= {"outcome": "unclear", "note": "call became too long",
                "say": _say(new, "to_human")}  # fmt: skip
        return _changes(state, new)
    if state["turn"] < s.max_turns and _ask_next(new, s.max_field_asks):
        return _changes(state, new)

    missing = [f for f in ("problem", "landmark") if not (new["details"][f] or new["visit"][f])]
    new["outcome"] = _booked_outcome(new)
    new["note"] = f"{' and '.join(missing)} not given" if missing else ""
    new["visit"] = pg.get_visit(new["visit"]["id"]) | {"original": new["visit"].get("original")}
    new["say"] = _say(new, "goodbye_confirmed", slot=_label(new), technician=new["visit"]["technician"])
    return _changes(state, new)


def _changes(old: CallState, new: CallState) -> dict:
    """Only what changed, because the list fields append whatever a node returns."""
    return {k: v for k, v in new.items() if old.get(k) != v}


def _ask_next(new: CallState, max_asks: int) -> bool:
    """Add the next question to `say`. False when there is nothing left to ask."""
    # A new time matters most when rescheduling. After "1", checking the time comes last.
    order = ["slot", "problem", "landmark"]
    if new["choice"] == "confirm" and not new["options"]:
        order = ["problem", "landmark", "slot"]
    for field in order:
        known = new["slot_settled"] if field == "slot" else new["details"][field] or new["visit"][field]
        times = new["asked"].get(field, 0)
        if known or (field != "slot" and times >= max_asks):
            continue
        if field == "slot" and new["choice"] == "confirm" and times and not new["options"]:
            new["slot_settled"] = True
            continue
        new["asked"] = new["asked"] | {field: times + 1}
        new["pending"] = field
        new["say"] = _repeat_question(new)
        return True
    return False


def _repeat_question(state: CallState) -> str:
    """The question for the detail that is pending."""
    if state["pending"] != "slot":
        return _say(state, f"ask_{state['pending']}")
    if state["options"]:
        options = ", ".join(
            phrase("option", state["language"], n=n, slot=_label(state, option))
            for n, option in enumerate(state["options"], 1)
        )
        return _say(state, "offer_options", options=options)
    if state["choice"] == "confirm":
        return _say(state, "check_slot", slot=_label(state))
    return _say(state, "ask_slot")


def _settle_slot(new: CallState, reply: CustomerReply) -> None:
    """Book an exact time, or say why not and offer real free ones."""
    first_day = date.fromisoformat(new["service_date"])
    last_day = first_day + timedelta(days=settings().booking_horizon_days - 1)
    windows = list(reply.slot_windows)

    # "4 to 6" after an offer means the offered day, not automatically tomorrow.
    offered = [o for o in new["options"] if o["slot"] in windows]
    if reply.slot_date:
        day = date.fromisoformat(reply.slot_date)
    else:
        day = date.fromisoformat(offered[0]["service_date"]) if offered else first_day

    if not first_day <= day <= last_day:
        new["say"] = _say(new, "slot_out_of_range", days=settings().booking_horizon_days)
        return _offer(new, first_day, last_day, windows)

    exact = reply.slot_certain and len(windows) in (1, 4)  # 4 = "any time is fine"
    if not exact:
        # "Maybe after lunch" uses up a try. "Morning" or "Thursday" is definite, only wide.
        if windows and not reply.slot_certain:
            new["slot_tries"] += 1
        new["say"] = _say(new, "slot_vague")
        return _offer(new, day, last_day, windows)

    current = new["visit"]
    if (current["service_date"] == day.isoformat() and current["slot"] in windows
            and not new["not_home"]):  # fmt: skip
        new |= {"slot_settled": True, "options": []}
        return None
    for slot in windows:
        if _book(new, {"service_date": day.isoformat(), "slot": slot}, quiet=True):
            return None
    wanted = {"service_date": day.isoformat(), "slot": windows[0]}
    new["say"] = _say(new, "slot_full", slot=_label(new, wanted))
    return _offer(new, day, last_day, None)


def _offer(new: CallState, first: date, last: date, windows: list[str] | None) -> None:
    """Offer up to three free times. With none left, a person has to help."""
    visit = new["visit"]
    free = pg.open_slots(visit["appliance"], first, last, windows or None)
    times = {(f["service_date"], f["slot"]): None for f in free}
    # Someone who pressed 1 can also stay where they are, if that fits what they asked for.
    if new["choice"] == "confirm" and visit["slot"] in (windows or []):
        times = {(visit["service_date"], visit["slot"]): None} | times
    new["options"] = [{"service_date": d, "slot": s} for d, s in list(times)[:3]]
    if not new["options"]:
        new |= {"outcome": "unclear", "note": "no free slot fits the request",
                "say": _say(new, "to_human")}  # fmt: skip


def _book(new: CallState, slot: dict, quiet: bool = False) -> bool:
    """Take the slot now, during the call, so what the customer hears is already true."""
    visit = new["visit"]
    same = (visit["service_date"], visit["slot"]) == (slot["service_date"], slot["slot"])
    if same or pg.book_first_free(
        visit["id"], visit["appliance"], slot["service_date"], slot["slot"],
        "Moved at the customer's request",
    ):  # fmt: skip
        original = visit.get("original") or {k: visit[k] for k in ("service_date", "slot")}
        new["visit"] = pg.get_visit(visit["id"]) | {"original": original}
        new |= {"slot_settled": True, "options": [], "not_home": False}
        new["say"] = _say(new, "slot_booked", slot=_label(new))
        return True
    if not quiet:  # someone else took it between the offer and the answer
        new["say"] = _say(new, "slot_full", slot=_label(new, slot))
        first = date.fromisoformat(slot["service_date"])
        last = date.fromisoformat(new["service_date"]) + timedelta(days=settings().booking_horizon_days - 1)
        _offer(new, first, last, None)
    return False


# --- Ways a call ends ----------------------------------------------------------------------


def human_handoff(state: CallState) -> dict:
    """Danger: safety advice, then an urgent case. Also for 'let me talk to a person'."""
    if state["reply"]["hazard"]:
        return {"outcome": "urgent", "note": state["inbound"]["text"], "say": _say(state, "hazard")}
    return {"outcome": "wants_human", "note": "asked for a person", "say": _say(state, "to_human")}


def stop_calling(state: CallState) -> dict:
    return {"outcome": "do_not_call", "say": _say(state, "do_not_call")}


def call_later(state: CallState) -> dict:
    """Busy now. Counts as an attempt, so the normal retry rule calls again."""
    return {"outcome": "call_later", "note": "customer was busy", "say": _say(state, "call_later")}


def wrap_up(state: CallState) -> dict:
    """Last words into the transcript. The caller of the graph stores it."""
    return {"transcript": [{"speaker": "agent", "text": state["say"]}] if state["say"] else []}


# --- Routing -------------------------------------------------------------------------------


def after_open(state: CallState) -> str:
    return "wrap_up" if state["outcome"] else "listen"


def after_listen(state: CallState) -> str:
    inbound = state["inbound"]
    if inbound["kind"] == "speech":
        return "understand_reply"
    picks_option = inbound["kind"] == "key" and inbound["text"] in [
        str(n) for n in range(1, len(state["options"]) + 1)
    ]
    return "detail_agent" if picks_option else "calling_agent"


def after_understanding(state: CallState) -> str:
    """Order matters: danger, then consent, then a person, then questions, then the rest."""
    reply = state["reply"]
    if reply["hazard"]:
        return "human_handoff"
    if reply["intent"] == "do_not_call":
        return "stop_calling"
    if reply["intent"] == "wants_human":
        return "human_handoff"
    if reply["intent"] == "call_later":
        return "call_later"
    if reply["question"]:
        return "answer_faq"
    return after_faq(state)


def after_faq(state: CallState) -> str:
    at_menu = state["choice"] is None
    return "calling_agent" if at_menu or state["reply"]["intent"] == "cancel" else "detail_agent"


def after_calling(state: CallState) -> str:
    if state["outcome"]:
        return "wrap_up"
    # A choice was just made (or 'not home' was said), so the detail agent takes over.
    just_chose = state["choice"] is not None and not state["pending"]
    return "detail_agent" if just_chose else "listen"


def after_detail(state: CallState) -> str:
    return "wrap_up" if state["outcome"] else "listen"


def build_call_graph(checkpointer=None):
    graph = StateGraph(CallState)
    for node in (open_call, listen, calling_agent, understand_reply, answer_faq, detail_agent,
                 human_handoff, stop_calling, call_later, wrap_up):  # fmt: skip
        graph.add_node(node.__name__, node)
    graph.add_edge(START, "open_call")
    graph.add_conditional_edges("open_call", after_open, ["listen", "wrap_up"])
    graph.add_conditional_edges("listen", after_listen, ["calling_agent", "understand_reply", "detail_agent"])
    graph.add_conditional_edges(
        "understand_reply",
        after_understanding,
        ["human_handoff", "stop_calling", "call_later", "answer_faq", "calling_agent", "detail_agent"],
    )
    graph.add_conditional_edges("answer_faq", after_faq, ["calling_agent", "detail_agent"])
    graph.add_conditional_edges("calling_agent", after_calling, ["listen", "detail_agent", "wrap_up"])
    graph.add_conditional_edges("detail_agent", after_detail, ["listen", "wrap_up"])
    graph.add_edge("human_handoff", "wrap_up")
    graph.add_edge("stop_calling", "wrap_up")
    graph.add_edge("call_later", "wrap_up")
    graph.add_edge("wrap_up", END)
    return graph.compile(checkpointer=checkpointer)
