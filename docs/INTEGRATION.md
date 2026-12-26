# Integration design: plugging into an existing booking platform

*Design only. Nothing on this page is built except the parts marked ✔. The Twilio adapter is tested with signed sample requests, not yet with a real call.* One-page PDF: [INTEGRATION.pdf](INTEGRATION.pdf)

**Principle.** The booking platform stays the owner of bookings. The agent works on a copy, sends every change back through the platform's API, and never writes to its database.

```mermaid
flowchart LR
  subgraph P["Existing booking platform"]
    PA["Booking API"]
    PDB[("Bookings DB")]
    PA --- PDB
  end
  subgraph A["Voice agent service"]
    IN["Webhook receiver<br/>checks signature, saves to inbox"]
    G["LangGraph<br/>calling → detail → decision ✔"]
    OUT["Outbox worker<br/>retries with backoff"]
    PG[("PostgreSQL ✔")]
    MG[("MongoDB ✔")]
    G --- PG
    G --- MG
    PG --> OUT
  end
  T["Twilio ✔<br/>(Exotel: same shape)"]
  H["Staff console ✔"]
  PA -- "1 booking.created / updated / cancelled" --> IN
  IN --> PG
  G -- "2 dial, speak" --> T
  T -- "3 keys, speech, call status" --> G
  OUT -- "4 PATCH /bookings/{id}" --> PA
  OUT -- "5 visit.* / case.* events" --> PA
  G -- "6 cases" --> H
  H -- "7 decision" --> G
```

| APIs | Purpose |
|---|---|
| Platform `GET /bookings?date=` · `GET /technicians?date=` · `GET /waiting-list` | Evening import, and a nightly comparison that catches missed webhooks |
| Platform `PATCH /bookings/{id}` with `If-Match: version` and `Idempotency-Key` | Confirm, move or cancel. The version stops us overwriting a change made by staff |
| Agent `POST /api/day/run` ✔ · `GET /api/day` ✔ · `POST /api/cases/{id}/resolve` ✔ | Start the calls, read the schedule, record a person's decision |

| Webhooks | Events |
|---|---|
| Platform → agent | `booking.created` `booking.updated` `booking.cancelled` `technician.unavailable` |
| Agent → platform | `visit.confirmed` `visit.rescheduled` `visit.cancelled` `slot.filled` `case.opened` `customer.opted_out` |
| Telephony → agent ✔ | `answered` `reply` (key or speech) `status` (no answer, busy, hung up) |

All webhooks are signed, carry an event id, answer 2xx only after saving, and may arrive twice or out of order.

| Tables | Status |
|---|---|
| `customers` `visits` `technicians` `technician_slots` `waiting_list` `call_responses` `schedule` | ✔ |
| `platform_links(visit_id, booking_id, version)`: which booking a visit belongs to | to add |
| `inbox(event_id PK, payload, processed_at)`: a repeated event is ignored | to add |
| `outbox(id, event, payload, attempts, sent_at)`: written in the same transaction as the schedule change | to add |

| If this fails | Then |
|---|---|
| Platform API is down | Changes wait in `outbox`, retried after 1, 5 and 30 min, then a staff alert. Calls continue |
| Platform changed the booking meanwhile (`409`/`412`) | Platform wins: reload, release our slot, open a case. The customer is told by a person |
| Two callers want one slot | The `UNIQUE` constraint lets one win; the other is offered new times ✔ |
| Webhook is lost, repeated or late | Nightly comparison · `inbox` key · older versions ignored |
| Speech, model or telephony fails in a call | Apology, slot held, urgent case ✔. Three failed calls in a row stop the round |
| Agent restarts in the middle | LangGraph continues from its PostgreSQL checkpoint ✔ |
| MongoDB is down | The day run stops and continues from its checkpoint later ✔, repeating only unfinished calls. Next step: send logs through `outbox` so calls need not wait |

**Before going live:** consent and recording notice, calling hours and do-not-disturb rules (TRAI) reviewed by legal, data kept in India, retention period for transcripts, one database schema and key per client company.
