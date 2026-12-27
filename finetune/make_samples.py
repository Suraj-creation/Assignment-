"""Writes samples.jsonl: 10 chat-format training examples, checked against the CustomerReply schema.

Dates assume the call is made on Monday 2026-12-28 about a visit on Tuesday 2026-12-29.
"""

import json
from pathlib import Path

from repair_agent.domain import CustomerReply

SYSTEM = (
    "Turn the customer's reply into CustomerReply JSON. Today is Monday 2026-12-28. "
    "Windows: 09-11, 11-13, 14-16, 16-18."
)
EMPTY = {"problem": None, "landmark": None, "slot_date": None, "slot_windows": [],
         "slot_certain": False, "question": None, "hazard": False}  # fmt: skip

SAMPLES = [
    ("My fridge is not cooling and there is water on the floor. I am opposite City Mall.",
     {"intent": "give_details", "language": "en", "problem": "not cooling, water on the floor",
      "landmark": "City Mall"}),
    ("वॉशिंग मशीन घूम नहीं रही है, घर हनुमान मंदिर के पास है",
     {"intent": "give_details", "language": "hi", "problem": "drum not spinning",
      "landmark": "Hanuman Mandir"}),
    ("Come sometime after lunch, maybe",
     {"intent": "reschedule", "language": "en", "slot_windows": ["14-16", "16-18"]}),
    ("kal nahi, parso subah 10 baje aana",
     {"intent": "reschedule", "language": "hi", "slot_date": "2026-12-30", "slot_windows": ["09-11"],
      "slot_certain": True}),
    ("Actually, I will not be home", {"intent": "not_home", "language": "en"}),
    ("गीज़र से जलने की बदबू आ रही है",
     {"intent": "give_details", "language": "hi", "problem": "burning smell from the geyser",
      "hazard": True}),
    ("AC thanda nahi kar raha, repair ka kitna paisa lagega?",
     {"intent": "question", "language": "hi", "problem": "not cooling",
      "question": "How much will the repair cost?"}),
    ("Do not call me again", {"intent": "do_not_call", "language": "en"}),
    ("मुझे अब विज़िट नहीं चाहिए, रद्द कर दीजिए", {"intent": "cancel", "language": "hi"}),
    ("Thursday at 5 in the evening works, we are behind the State Bank",
     {"intent": "reschedule", "language": "en", "landmark": "State Bank", "slot_date": "2026-12-31",
      "slot_windows": ["16-18"], "slot_certain": True}),
]  # fmt: skip


def main() -> None:
    lines = []
    for text, label in SAMPLES:
        reply = CustomerReply(**(EMPTY | label))
        messages = [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": text},
            {"role": "assistant", "content": json.dumps(reply.model_dump(), ensure_ascii=False)},
        ]
        lines.append(json.dumps({"messages": messages}, ensure_ascii=False))
    (Path(__file__).parent / "samples.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
