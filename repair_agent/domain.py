"""The vocabulary shared by all three agents."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

SlotCode = Literal["09-11", "11-13", "14-16", "16-18"]
SLOTS: list[str] = ["09-11", "11-13", "14-16", "16-18"]

Intent = Literal[
    "give_details",
    "confirm",
    "cancel",
    "reschedule",
    "not_home",
    "question",
    "do_not_call",
    "call_later",
    "wants_human",
    "unclear",
]


class CustomerReply(BaseModel):
    """Structured JSON for one thing the customer said, in Hindi or English."""

    intent: Intent = Field(description="The main thing the customer wants with this reply.")
    language: Literal["en", "hi"] = Field(
        description="'hi' for Hindi in any script, including Hinglish such as 'kal aana'; else 'en'."
    )
    problem: str | None = Field(
        description="What is wrong with the appliance, as a short English phrase. Null if not said."
    )
    landmark: str | None = Field(
        description="Name of the place near the address, in Latin script, without words like 'near' or "
        "'next to'. Null if not said."
    )
    slot_date: str | None = Field(
        description="Requested visit date as YYYY-MM-DD. Null if no day was mentioned."
    )
    slot_windows: list[SlotCode] = Field(
        description="Every visit window that fits the time they asked for. Empty if no time was said."
    )
    slot_certain: bool = Field(
        description="True only if they clearly committed to a time. False for 'maybe', 'sometime', "
        "'shayad', or when no time was said."
    )
    question: str | None = Field(
        description="A question the customer asked about the service, in English. Null if none."
    )
    hazard: bool = Field(
        description="True for any danger: burning smell, smoke, sparks, electric shock, gas leak, fire."
    )


class GroundedAnswer(BaseModel):
    """An FAQ answer that is allowed to say 'I do not know'."""

    status: Literal["answered", "partial", "not_found"] = Field(
        description="answered: the context fully answers the question. partial: only a related fact "
        "is in the context. not_found: the context does not help."
    )
    answer: str = Field(
        description="At most two short spoken sentences using only facts in the context. Empty if not_found."
    )
    source_ids: list[str] = Field(description="Ids of the context passages used.")


# How a call ended. The decision agent turns each of these into an action.
Outcome = Literal[
    "confirmed",
    "rescheduled",
    "cancelled",
    "not_home",
    "declined",
    "no_answer",
    "wrong_key",
    "unclear",
    "urgent",
    "do_not_call",
    "call_later",
    "wants_human",
    "suppressed",
    "system_error",
]


class HumanCase(BaseModel):
    """Something a person has to look at."""

    code: str
    urgency: Literal["high", "normal"] = "normal"
    # Blocking: the technician must not travel until a person decides.
    blocking: bool = True


class Decision(BaseModel):
    """One choice made by the decision agent, with its one-line reason."""

    action: str
    reason: str
    visit_status: str | None = None
    slot: Literal["confirm", "hold", "release", "none"] = "none"
    human: HumanCase | None = None


class CallRequest(BaseModel):
    call_id: str
    visit_id: str
    purpose: Literal["confirm", "waitlist_offer"] = "confirm"
    attempt: int = 1


def slot_label(day: date | str, slot: str, language: str = "en") -> str:
    """'Tuesday 29 December, 9 to 11 AM', in the customer's language."""
    day = date.fromisoformat(day) if isinstance(day, str) else day
    if language == "hi":
        weekday = ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"]
        month = ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर",
                 "अक्टूबर", "नवंबर", "दिसंबर"]  # fmt: skip
        window = {
            "09-11": "सुबह 9 से 11 बजे",
            "11-13": "सुबह 11 से दोपहर 1 बजे",
            "14-16": "दोपहर 2 से 4 बजे",
            "16-18": "शाम 4 से 6 बजे",
        }[slot]
        return f"{weekday[day.weekday()]} {day.day} {month[day.month - 1]}, {window}"
    window = {
        "09-11": "9 to 11 AM",
        "11-13": "11 AM to 1 PM",
        "14-16": "2 to 4 PM",
        "16-18": "4 to 6 PM",
    }[slot]
    return f"{day:%A} {day.day} {day:%B}, {window}"
