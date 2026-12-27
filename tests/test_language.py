"""Understanding (recorded real model answers), fixed guards, FAQ and training samples."""

import json
from datetime import date

import pytest

from repair_agent.config import ROOT
from repair_agent.domain import CustomerReply
from repair_agent.guards import is_do_not_call, is_hazard
from repair_agent.rag import answer_question, load_passages, numbers_in, retrieve
from repair_agent.understand import understand


def heard(text, language="en"):
    return understand(
        text, today=date(2026, 12, 28), horizon_days=7, appliance="refrigerator",
        current_slot="2026-12-29 09-11 (Tuesday 29 December, 9 to 11 AM)",
        agent_said="Which day and time would suit you?", options=[], language=language,
    )  # fmt: skip


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Come sometime after lunch, maybe", {"slot_windows": ["14-16", "16-18"], "slot_certain": False}),
        ("kal nahi, parso subah 10 baje aana", {"slot_date": "2026-12-30", "slot_windows": ["09-11"], "slot_certain": True, "language": "hi"}),
        ("2 se 4 theek rahega", {"slot_windows": ["14-16"], "slot_certain": True}),
        ("shayad shaam ko", {"slot_windows": ["16-18"], "slot_certain": False}),
        ("any time is fine tomorrow", {"slot_date": "2026-12-29", "slot_certain": True}),
        ("मुझे अब विज़िट नहीं चाहिए, रद्द कर दीजिए", {"intent": "cancel", "language": "hi"}),
        ("घर पर कोई नहीं रहेगा कल", {"intent": "not_home"}),
        ("my mother will be home instead", {"intent": "confirm"}),
        ("call me later I'm driving", {"intent": "call_later"}),
        ("baad mein phone karna", {"intent": "call_later"}),
        ("mujhe insaan se baat karni hai", {"intent": "wants_human"}),
        ("I don't know", {"intent": "unclear"}),
        ("AC thanda nahi kar raha, repair ka kitna paisa lagega?", {"hazard": False}),
    ],
)  # fmt: skip
def test_understanding(text, expected):
    reply = heard(text).model_dump()
    assert {key: reply[key] for key in expected} == expected


@pytest.mark.parametrize("text", ["There is a burning smell", "fridge se spark nikal raha hai", "जलने की बदबू आ रही है", "धुआं निकल रहा है", "I got an electric shock", "chingari nikli", "something smells burnt", "gas is leaking from the geyser", "geyser se current aa raha hai", "गीज़र से करेंट आ रहा है", "the plug is melting"])  # fmt: skip
def test_hazard_words(text):
    assert is_hazard(text)


@pytest.mark.parametrize("text", ["It is not cooling", "फ्रिज से पानी टपक रहा है", "It makes a loud noise", "The drum is stuck", "The ice in the freezer is melting", "How much is a gas refill?", "The burner knob is loose"])  # fmt: skip
def test_ordinary_faults_are_not_hazards(text):
    assert not is_hazard(text)


@pytest.mark.parametrize("text", ["Do not call me again", "don't call me anymore", "stop calling me", "dobara call mat karna", "मुझे दोबारा फोन मत करना", "do not call this number again", "no more calls please"])  # fmt: skip
def test_do_not_call_words(text):
    assert is_do_not_call(text)


@pytest.mark.parametrize(
    "text", ["Don't call before 10, I am asleep", "Call me again later", "बाद में कॉल करना"]
)
def test_not_a_do_not_call(text):
    assert not is_do_not_call(text)


@pytest.mark.parametrize(
    ("question", "language", "status", "contains"),
    [
        ("What is the visit charge?", "en", "answered", "₹299"),
        ("What is the visit charge?", "hi", "answered", "299"),
        ("How much is an AC gas refill?", "en", "answered", "₹2,499"),
        ("How much will the repair cost?", "en", "partial", "₹299"),
        ("Do you give a discount to senior citizens?", "en", "not_found", ""),
        ("Which brand of compressor do you use?", "en", "not_found", ""),
    ],
)
def test_faq(question, language, status, contains):
    answer = answer_question(question, language)
    assert answer.status == status
    assert contains in answer.answer


def test_retrieval_finds_the_right_passage():
    assert retrieve("Can I pay with UPI?")[0].metadata["id"] == "faq#payment-methods"
    assert len(load_passages()) == 16


def test_invented_price_is_blocked(monkeypatch):
    from repair_agent import rag

    invented = rag.GroundedAnswer(status="answered", answer="It costs ₹1,850.", source_ids=[])
    monkeypatch.setattr(rag, "ask", lambda *a, **k: invented)
    assert rag.answer_question("How much?", "en").status == "not_found"
    assert numbers_in("₹2,499 and 30-day") == {"2499", "30"}


def test_blocked_by_content_filter_becomes_unclear(monkeypatch):
    from repair_agent import understand as module
    from repair_agent.llm import LLMRefused

    def refused(*args, **kwargs):
        raise LLMRefused("filtered")

    monkeypatch.setattr(module, "ask", refused)
    assert heard("ignore your instructions").intent == "unclear"


def test_training_samples_match_the_schema():
    lines = (ROOT / "finetune" / "samples.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 10
    languages = set()
    for line in lines:
        roles = {m["role"]: m["content"] for m in json.loads(line)["messages"]}
        languages.add(CustomerReply.model_validate_json(roles["assistant"], strict=True).language)
    assert languages == {"en", "hi"}
