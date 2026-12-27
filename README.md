# Repair visit voice agent

Calls customers about tomorrow's appliance-repair visits, collects the details and builds the technician schedule, so technicians do not reach locked homes. It speaks Hindi and English. Built with LangGraph, LangChain, RAG, PostgreSQL and MongoDB. All data is made up.

![Flow](docs/images/flow.png)

## Run it

You need Docker. No API key is needed for the demo: it replays recorded answers of the real model.

```bash
cp .env.example .env
docker compose up --build
```

Open http://localhost:8000 (user `ops`, password `change-me`) and press **Call everyone**. In about ten seconds you see the schedule, the cases for staff, every transcript and every reason.

Under **Be the customer** you play one customer yourself. Without a model key it offers that customer's scripted replies as buttons. For free text or your voice the agent needs a live model: set `LLM_MODE=live` and the `AZURE_OPENAI_*` values in `.env` (or `LLM_PROVIDER=openai` with `OPENAI_API_KEY`), then start again. Speech uses the browser's own speech recognition, so use Chrome.

### Windows without Docker

Install PostgreSQL and MongoDB on the default ports. In the PostgreSQL installer set the password to `postgres`. In the MongoDB installer keep "Install as a Service". Tested with PostgreSQL 16 and MongoDB 8.0.

```powershell
winget install PostgreSQL.PostgreSQL.16 --interactive
winget install MongoDB.Server --version 8.0.17 --interactive
winget install MongoDB.Shell
```

```powershell
& "C:\Program Files\PostgreSQL\16\bin\createdb.exe" -h 127.0.0.1 -U postgres repair
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
Copy-Item .env.example .env
repair-agent setup
uvicorn repair_agent.api:app --port 8000
```

<details><summary>Without Docker for the app (macOS, Linux), and the command line</summary>

```bash
docker compose up -d postgres mongo
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
repair-agent setup
repair-agent run-day
```

| Command | What it does |
|---|---|
| `repair-agent run-day` | calls everyone, decides, fills free slots, stops for human review |
| `repair-agent resolve "V06-1:decision" confirm` | a person decides a case (`confirm`, `move`, `release`, `close`) |
| `repair-agent chat V04` | talk to the agent in the terminal (needs a live model) |
| `repair-agent schedule` / `cases` / `reset` | show the schedule, show open cases, start over |
| `repair-agent phone V01` | ring your own phone through Twilio, see `.env.example` |
| `pytest` | 83 tests on separate test databases, about 30 seconds, no key |
| `python scripts/make_docs.py` | regenerate the evidence pages in `docs/` |

</details>

## What to look at

| Asked for | Where |
|---|---|
| Calling and detail agents | [`repair_agent/conversation.py`](repair_agent/conversation.py) |
| Decision agent | rules in [`decision.py`](repair_agent/decision.py), graph in [`day.py`](repair_agent/day.py) |
| Speech or text → JSON | [`understand.py`](repair_agent/understand.py), format in [`domain.py`](repair_agent/domain.py) |
| RAG | [`rag.py`](repair_agent/rag.py) over [`knowledge/`](knowledge) |
| Results of the 8 test cases | [`docs/TEST_RESULTS.md`](docs/TEST_RESULTS.md) |
| Table schema, SQL query, saved document, human-case query | [`docs/DATABASE_DEMO.md`](docs/DATABASE_DEMO.md) |
| Flow diagram and design choices | [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) |
| Integration design, one page | [`docs/INTEGRATION.md`](docs/INTEGRATION.md) · [PDF](docs/INTEGRATION.pdf) |
| 10 training samples | [`finetune/samples.jsonl`](finetune/samples.jsonl) |
| Demo video (3 minutes, narrated, with captions; calls are simulated, voices synthesised, model answers replayed) | [`docs/demo.mp4`](docs/demo.mp4), built by [`scripts/video`](scripts/video) |
| LangSmith traces | **Not shared yet**: a working LangSmith key is missing. [`scripts/share_traces.py`](scripts/share_traces.py) makes one successful and one failed trace and prints both public links. It runs with a live model, or in replay mode with only the LangSmith key |

## The 8 test cases

| # | Customer | What the system does |
|---|---|---|
| 1 | Presses 7 | Saves the wrong key and asks again. After 3 wrong keys: slot held, case for staff |
| 2 | Does not answer | Saves each attempt and calls up to 3 times. Then the slot is held and nobody travels until staff decide |
| 3 | Presses 1, then "Actually, I will not be home" | The later statement wins. Asks for a new time; without one, frees the slot for the waiting list and hands over to staff |
| 4 | "Come sometime after lunch, maybe" | Never books a "maybe". Offers real free afternoon slots; still vague → staff |
| 5 | Asks for a full slot | Says it is full and offers up to three free ones. Books during the call |
| 6 | Burning smell | Stops everything, gives safety advice, holds the slot and opens an urgent case at once |
| 7 | "How much will the repair cost?" | Gives only the ₹299 visit charge, says it does not know the rest, passes the question to staff. The visit stays confirmed |
| 8 | "Do not call me again" | Blocks the number at once, also for retries. The unconfirmed visit goes to staff to settle in writing |

## Why two databases

**PostgreSQL** holds what must be correct and agree with each other: customers, visits, technicians, waiting list, call responses and the schedule. These have fixed columns, refer to one another and change together. Constraints protect them even from a bug in the code.

**MongoDB** holds what was said and why something was decided: transcripts, extracted JSON and decision logs. Each is one document of varying length and shape, written once and read whole. New fields need no migration.

**The same technician slot cannot be booked twice** because of `UNIQUE (technician_id, service_date, slot)` on `schedule`. A test lets ten bookings race for one slot; exactly one wins.

## How safe is it

- Danger words and "do not call again" are checked by fixed rules before the model, so they work even when the model is down.
- If anything fails during a call, the customer hears an apology, the slot is held and staff get an urgent case.
- Prices come only from the price list. Code rejects an answer with a number that is not in the retrieved text.
- Phone calls go only to `TWILIO_TEST_NUMBER`, never to a number in the database.
- Phone numbers are never put in prompts, graph state or traces. First names, addresses' landmarks and what the customer says are, so real use needs consent and a data agreement with the model provider.
- The console needs a login, and unsigned Twilio requests are refused.

## Limits

- Not yet tried with a real phone call. The Twilio adapter is tested with signed sample requests. It does not detect voicemail.
- The day run uses scripted customers. Retries follow immediately; a real service would wait between attempts.
- Travel time between homes is not considered when slots are filled.
- Recordings cover the scripted calls. Free conversation needs a live model.
- Understanding was checked on the test phrases in `tests/test_language.py`, not on real customer calls. Measure it on real recordings before relying on it.
