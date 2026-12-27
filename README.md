<div align="center">

# Repair visit voice agent

**Calls every customer the day before a repair visit, so technicians do not reach locked homes.**<br>
Hindi and English. Keys, speech or text. A person takes over whenever it matters.

[![tests](https://github.com/Suraj-creation/Assignment-/actions/workflows/tests.yml/badge.svg)](https://github.com/Suraj-creation/Assignment-/actions/workflows/tests.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-1.x-1C3C3C?logo=langchain&logoColor=white)
![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![MongoDB 8](https://img.shields.io/badge/MongoDB-8.0-47A248?logo=mongodb&logoColor=white)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-green.svg)](LICENSE)

[Demo](#demo) · [How it works end to end](#end-to-end) · [Architecture](#architecture) · [Tech stack](#tech-stack) · [Run it](#run-it) · [Deliverables](#deliverables) · [Licence](#licence)

</div>

![Final schedule after every visit is confirmed, moved or filled](docs/images/app/6-final.png)

All people, phone numbers and bookings in this repository are made up. The calls are simulated.

## Demo

https://github.com/user-attachments/assets/a930fa85-8dd0-42f4-9cae-61cde760eea2

Three minutes, with sound: all 8 test cases, the full day, both databases and the integration design. The voices are synthesised and the model answers are replayed from recordings. [Full-quality file](https://github.com/Suraj-creation/Assignment-/raw/main/docs/demo.mp4) · [How the video is built](scripts/video).

## End to end

The screenshots are from the running app, on mock data.

### 1. Tomorrow's visits

Ten visits across three technicians. Nothing is confirmed yet. **Call everyone** starts the day.

![Schedule by technician before any call](docs/images/app/1-start.png)

### 2. The calls

Calls run in parallel. You can also play one customer yourself with the keypad, your voice or text.

| Wrong key, in Hindi | Burning smell | Slot already full | Price question |
|:---:|:---:|:---:|:---:|
| <img src="docs/images/app/call-hindi-wrong-key.png" alt="Customer presses 7 and the agent repeats the menu in Hindi" width="220"> | <img src="docs/images/app/call-burning-smell.png" alt="Agent gives safety advice and hands over to a person" width="220"> | <img src="docs/images/app/call-full-slot.png" alt="Agent says the slot is full and offers three free ones" width="220"> | <img src="docs/images/app/call-price-question.png" alt="Agent gives only the visit charge and passes the rest to staff" width="220"> |
| Saves the key and asks again | Stops, advises, opens an urgent case | Offers real free slots | Answers only from the price list |

### 3. Slots are decided and refilled

Freed slots are offered to the waiting list. Green means travel, amber means do not travel.

![Day paused for staff review with slots filled from the waiting list](docs/images/app/2-paused.png)

### 4. A person handles what the agent should not

Urgent, unclear and do-not-call cases wait for staff, each with its reason. The graph pauses here and resumes after the decision, even after a restart.

![Cases that need a person](docs/images/app/3-needs-person.png)

### 5. Every choice has a reason

![Decision log with one-line reasons](docs/images/app/4-decisions.png)

### 6. No double booking

Staff try to move a visit into a slot that is taken. The app refuses.

![The app refuses a move into a taken slot](docs/images/app/5-double-booking.png)

### 7. Final schedule

Shown at the top of this page: nine visits confirmed, one slot open, nothing left on hold.

## Architecture

![Agent flow](docs/images/flow.png)

Two LangGraph graphs:

| Graph | Runs | Does |
|---|---|---|
| **Call graph** | once per customer | calling agent, understanding, FAQ retrieval, detail agent, human handoff. `interrupt()` waits for each customer reply |
| **Day graph** | once per day | fans calls out with `Send`, runs the decision agent, offers freed slots, pauses for human review |

State is checkpointed in PostgreSQL. Design choices are in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md), and the graphs as generated from the code in [`docs/GRAPHS.md`](docs/GRAPHS.md).

## Tech stack

| Layer | Technology | Used for |
|---|---|---|
| Agents | LangGraph 1.x, LangChain 1.x | two graphs, interrupts, structured output |
| Model | `gpt-4.1-mini` through Azure OpenAI or OpenAI | understanding replies. Recorded answers replay without a key |
| Retrieval | all-MiniLM-L6-v2 on ONNX Runtime | FAQ and price list, embedded locally |
| Relational data | PostgreSQL 16, psycopg 3 | visits, responses, schedule, graph checkpoints |
| Documents | MongoDB 8.0, PyMongo | transcripts, extracted JSON, decision logs |
| API and console | FastAPI, Uvicorn, one static HTML file | staff console and call simulator, no build step |
| Telephony | Twilio adapter | optional real call, to one test number only |
| Tracing | LangSmith | optional run traces |
| Quality | pytest, Ruff, GitHub Actions | 83 tests and lint on every push |
| Packaging | Docker Compose | app, PostgreSQL and MongoDB in one command |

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
| `pytest` | 83 tests on separate test databases, no key |
| `python scripts/make_docs.py` | regenerate the evidence pages in `docs/` |

</details>

## The 8 test cases

All pass. Full transcripts are in [`docs/TEST_RESULTS.md`](docs/TEST_RESULTS.md).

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
- Integration with an existing booking platform is a design, not built.

## Project layout

```text
repair_agent/   agents, graphs, rules, stores, API and the console page
knowledge/      FAQ and price list used for retrieval
data/           mock data, scripted customers, test cases, recorded model answers
queries/        SQL and MongoDB queries for the database demo
tests/          83 tests
docs/           diagrams, results, integration design, demo video
scripts/        evidence pages, LangSmith traces, demo video build
finetune/       10 sample training examples (JSONL)
```

## Deliverables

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
| 3-minute demo video | [`docs/demo.mp4`](docs/demo.mp4), built by [`scripts/video`](scripts/video) |
| LangSmith traces | **Public links not added yet.** [`scripts/share_traces.py`](scripts/share_traces.py) makes one successful and one failed trace. With a send-only key (`lsv2_tr_…`) it sends them, and they are shared from LangSmith |

## Licence

The code and documents are under the [MIT licence](LICENSE).

Third-party parts keep their own licences:

| Part | Licence |
|---|---|
| LangGraph, LangChain, LangSmith, FastAPI, Pydantic Settings, Twilio, Rich, ONNX Runtime | MIT |
| Uvicorn, NumPy | BSD-3-Clause and others |
| PyMongo, tokenizers, python-multipart | Apache-2.0 |
| psycopg | LGPL-3.0 |
| all-MiniLM-L6-v2 embedding model, downloaded at setup | Apache-2.0 |
| Demo video voices: Kokoro | Apache-2.0 |
| Demo video music: "Happy Beats Business Moves Vol. 1" by Sascha Ende ([ende.app](https://ende.app)), trimmed and lowered under speech | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
