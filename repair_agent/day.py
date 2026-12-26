"""The whole day as a LangGraph: call everyone -> decide -> fill free slots -> ask a human.

plan -> call_customer (many at once) -> decision_agent -+-> call_customer  (retries, offers)
                                                        +-> human_review   (pauses for staff)
                                                        +-> END
"""

from collections.abc import Callable
from datetime import date
from operator import add
from typing import Annotated, TypedDict

from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, Send, interrupt

from . import decision, mongo
from . import postgres as pg
from .calls import simulate_call
from .config import settings
from .domain import CallRequest


class DayState(TypedDict, total=False):
    service_date: str
    next_calls: list[dict]
    results: Annotated[list[dict], add]  # parallel calls each append one result
    settled: int  # how many results the decision agent has already handled
    offered: Annotated[list[str], add]  # waiting-list ids already offered a slot today


def plan(state: DayState) -> dict:
    """Everyone booked for the day who has not been called yet."""
    visits = pg.visits_to_confirm(date.fromisoformat(state["service_date"]))
    return {
        "settled": len(state.get("results", [])),  # not 0: this day may have run before
        "next_calls": [CallRequest(call_id=f"{v}-1", visit_id=v).model_dump() for v in visits],
    }


def decision_agent(state: DayState) -> dict:
    """Settle every new call result, then offer whatever is free to the waiting list."""
    day = date.fromisoformat(state["service_date"])
    results = state.get("results", [])
    retries = []
    for result in results[state["settled"] :]:
        if decision.settle_call(result).action == "call_again":
            attempt = result["attempt"] + 1
            visit_id = result["visit_id"]
            retries.append(CallRequest(call_id=f"{visit_id}-{attempt}", visit_id=visit_id, attempt=attempt))
    offers = decision.offer_open_slots(day, state.get("offered", []))
    calls = retries + [call for _, call in offers]
    if not calls:
        decision.explain_open_slots(day)
    return {
        "settled": len(results),
        "offered": [waiting_id for waiting_id, _ in offers],
        "next_calls": [c.model_dump() for c in calls],
    }


def human_review(state: DayState) -> dict:
    """Pause until staff decide the held visits. The pause is a saved checkpoint, so it survives
    a restart. Freed slots go back to the decision agent and its waiting list."""
    cases = mongo.human_cases(blocking=True)
    answers = interrupt(
        {"cases": [{"id": c["_id"], "reason": c["reason"], "code": c["human"]["code"]}
                   for c in cases]}
    )  # fmt: skip
    for answer in answers:
        decision.resolve_case(**answer)
    return {}


def make_calls(state: DayState) -> list[Send] | str:
    if state["next_calls"]:
        return [Send("call_customer", call) for call in state["next_calls"]]
    return "decision_agent"


def after_decision(state: DayState) -> list[Send] | str:
    if state["next_calls"]:
        return [Send("call_customer", call) for call in state["next_calls"]]
    return "human_review" if mongo.human_cases(blocking=True) else END


def build_day_graph(caller: Callable[[CallRequest], dict] = simulate_call, checkpointer=None):
    def call_customer(call: dict) -> dict:
        return {"results": [caller(CallRequest(**call))]}

    graph = StateGraph(DayState)
    graph.add_node("plan", plan)
    graph.add_node("call_customer", call_customer)
    graph.add_node("decision_agent", decision_agent)
    graph.add_node("human_review", human_review)
    graph.add_edge(START, "plan")
    graph.add_conditional_edges("plan", make_calls, ["call_customer", "decision_agent"])
    graph.add_edge("call_customer", "decision_agent")
    graph.add_conditional_edges("decision_agent", after_decision, ["call_customer", "human_review", END])
    graph.add_edge("human_review", "decision_agent")
    return graph.compile(checkpointer=checkpointer)


# --- Running it ----------------------------------------------------------------------------


def day_graph(caller: Callable[[CallRequest], dict] = simulate_call):
    return build_day_graph(caller, PostgresSaver(pg.pool()))


def _config(day: date) -> dict:
    return {"configurable": {"thread_id": f"day-{day}"}, "run_name": "service_day",
            "max_concurrency": settings().parallel_calls, "recursion_limit": 60}  # fmt: skip


def waiting_for_human(day: date) -> bool:
    return "human_review" in day_graph().get_state(_config(day)).next


def run_day(day: date, caller: Callable[[CallRequest], dict] = simulate_call) -> dict:
    """Call everyone not called yet, build the schedule and stop at human review if needed."""
    graph = day_graph(caller)
    unfinished = graph.get_state(_config(day)).next
    if "human_review" in unfinished:
        raise ValueError("This day is waiting for human review; resolve the open cases first")
    # After a crash, None continues from the last checkpoint instead of calling everyone again.
    graph.invoke(None if unfinished else {"service_date": day.isoformat()}, _config(day))
    return {"day": day.isoformat(), "waiting_for_human": waiting_for_human(day)}


def resolve(day: date, answer: dict, caller: Callable[[CallRequest], dict] = simulate_call) -> dict:
    """A person decides one case. Resumes the paused day when the case was holding it up."""
    case = next((c for c in mongo.human_cases() if c["_id"] == answer["case_id"]), None)
    if case and case["human"]["blocking"] and waiting_for_human(day):
        decision.check_answer(**answer)  # an impossible answer must not break the paused run
        day_graph(caller).invoke(Command(resume=[answer]), _config(day))
    else:
        decision.resolve_case(**answer)
    return {"case_id": answer["case_id"], "waiting_for_human": waiting_for_human(day)}
