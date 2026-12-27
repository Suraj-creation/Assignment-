"""Makes the two LangSmith traces the assignment asks for and prints their public links.

    LLM_MODE=live LANGSMITH_TRACING=true LANGSMITH_API_KEY=... python scripts/share_traces.py

With LLM_MODE=replay no model key is needed: model answers come from the recordings, and the
failed trace is caused by a line that has no recording.

1. Successful: a customer asks an unanswerable price question and still confirms the visit.
2. Failed: the same system with the model endpoint broken on purpose. The trace ends in an error;
   the customer hears an apology, the slot is held and a person gets an urgent case.
Mock data only. The links are public: anyone who has one can open the trace.
"""

import json
import os
import time

from langsmith import Client
from langsmith.utils import LangSmithError

from repair_agent import calls, setup
from repair_agent.config import ROOT, settings
from repair_agent.decision import settle_call
from repair_agent.domain import CallRequest


def run(call_id: str, script: list[str]) -> None:
    result = calls.simulate_call(CallRequest(call_id=call_id, visit_id="V07"), script)
    print(f"{call_id}: {result['outcome']} -> {settle_call(result).action}")


def share(client: Client, call_id: str) -> str:
    project = os.environ.get("LANGSMITH_PROJECT", "default")
    for _ in range(30):  # traces are uploaded in the background
        roots = client.list_runs(project_name=project, is_root=True, limit=20)
        for root in roots:
            if (root.inputs or {}).get("request", {}).get("call_id") == call_id and root.end_time:
                return client.share_run(root.id)
        time.sleep(2)
    raise SystemExit(f"Trace {call_id} did not arrive in project {project}")


def main() -> None:
    if os.environ.get("LANGSMITH_TRACING") != "true":
        raise SystemExit("Set LANGSMITH_TRACING=true and LANGSMITH_API_KEY")
    client, stamp = Client(), int(time.time())
    live = settings().llm_mode == "live"
    script = calls.customer_scripts()["V07"][0]
    print(f"Model answers: {'live' if live else 'replayed from data/recordings'}")
    setup.reset_all()
    run(f"trace-success-{stamp}", script)

    setup.reset_all()
    if live:
        settings().azure_openai_deployment = "deployment-that-does-not-exist"
        settings().openai_api_key = ""  # no backup either
    else:  # a cached answer would hide a broken endpoint, so say something never recorded
        script = [script[0], "Something no recording has an answer for"]
    run(f"trace-failed-{stamp}", script)

    client.flush()
    try:
        links = {
            "successful": share(client, f"trace-success-{stamp}"),
            "failed": share(client, f"trace-failed-{stamp}"),
        }
    except LangSmithError:  # a tracing key (lsv2_tr_...) can send runs but not read or share them
        print(
            f"The key cannot read or share traces. In LangSmith, open project "
            f"{os.environ.get('LANGSMITH_PROJECT', 'default')}, find trace-success-{stamp} and "
            f"trace-failed-{stamp}, and press Share on each."
        )
        return
    print(json.dumps(links, indent=2))
    (ROOT / "docs" / "langsmith_traces.json").write_text(json.dumps(links, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
