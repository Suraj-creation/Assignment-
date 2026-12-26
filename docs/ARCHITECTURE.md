# Flow and design

## Flow

```mermaid
flowchart TD
  S([10 visits for tomorrow]) --> C

  subgraph CALL["One call, many in parallel"]
    C["<b>Calling agent</b><br/>Press 1 confirm, 2 cancel, 3 reschedule"]
    D["<b>Detail agent</b><br/>time slot, problem, landmark → JSON"]
    R["<b>FAQ (RAG)</b><br/>answers only from FAQ and price list"]
    X["<b>Human handoff</b><br/>safety advice, urgent case"]
    C -- "7, 8, 9…: ask again, 3 tries" --> C
    C -- "1 or 3" --> D
    D -- "question" --> R --> D
    D -- "burning smell, 'give me a person'" --> X
    C -- "same, at any time" --> X
  end

  C -- "2, no answer, wrong keys" --> B
  D -- "done, not home, too vague" --> B
  X --> B
  B["<b>Decision agent</b><br/>keep, move, release or hold each slot,<br/>one-line reason for each"]
  B -- "no answer: call again, up to 3" --> C
  B -- "free slot: offer to waiting list" --> C
  B -- "visits on hold" --> H["<b>Human review</b><br/>graph pauses, state is saved"]
  H -- "keep, move, cancel" --> B
  B --> F([Final schedule])
```

The graphs exactly as compiled are in [GRAPHS.md](GRAPHS.md).

## Two graphs, and why

- **Call graph** (`conversation.py`): one per call, one saved thread per call. The `listen` node stops with `interrupt()` until the customer acts. A script, the web console and Twilio webhooks all resume the same graph.
- **Day graph** (`day.py`): runs many calls at once with `Send`, then the decision agent, then loops for retries and waiting-list offers. `human_review` also uses `interrupt()`, so the day waits for staff and survives a restart.

They are separate because a phone call pauses many times at its own speed. If it were nested in the day graph, one slow customer would hold up all the others.

## What uses a model, and what does not

| Step | Model? | Why |
|---|---|---|
| Speech or text → `CustomerReply` JSON | Yes | Free speech in two languages |
| FAQ answer | Yes, only from retrieved text | Natural answer in the customer's language |
| Danger words, "do not call again" | **Rule first**, then model | Must work even if the model is down |
| What the agent says | No, fixed phrases | Reviewed wording, no invented promises, no delay |
| Schedule and waiting list | No, rules | Same input gives the same schedule, and every reason can be checked |

## Slot policy

| How the call ended | Slot | Who decides next |
|---|---|---|
| Confirmed | kept, technician goes | – |
| Moved | new slot booked during the call, old one free | – |
| Cancelled | free → waiting list | – |
| Pressed 3 or "not home", no exact new time | free → waiting list | Staff agree a new time |
| No answer ×3, wrong keys ×3, vague without pressing 3 | **held, nobody travels** | Staff |
| Danger, or technical failure | **held**, urgent case | Staff, first in the queue |
| "Do not call again" before confirming | **held**, number blocked | Staff, in writing |
| "Do not call again" after confirming | kept, number blocked | – |
| Waiting-list offer not taken | next waiting customer | – |

Waiting-list customers are called before they get the slot. Otherwise the technician could reach a locked home again, which is the problem this system exists to prevent.

## RAG

16 passages, one per heading, so a price is never separated from its service. Embeddings are all-MiniLM-L6-v2 on CPU. The detail agent translates the question to English first, so a small English model is enough for Hindi too. Three checks stop invented answers: the prompt allows only the retrieved text, the model must return `answered`, `partial` or `not_found`, and code rejects any number that is not in the retrieved text. `partial` and `not_found` open a case for staff.

"How much will the repair cost?" is `partial`: the agent gives the ₹299 visit charge from the price list, says it cannot tell more, and passes the question on.

## Double booking

`UNIQUE (technician_id, service_date, slot)` in [`schema.sql`](../repair_agent/schema.sql). Moving a visit is one SQL statement, so the old slot is only given up if the new one is won. `tests/test_postgres.py` lets ten threads race for one slot: one wins and the other nine keep what they had.
