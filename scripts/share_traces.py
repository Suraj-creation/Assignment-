"""Makes the two LangSmith traces the assignment asks for and prints their public links.

    LLM_MODE=live LANGSMITH_TRACING=true LANGSMITH_API_KEY=... python scripts/share_traces.py

1. Successful: a customer asks an unanswerable price question and still confirms the visit.
2. Failed: the same system with the model endpoint broken on purpose. The trace ends in an error;
   the customer hears an apology, the slot is held and a person gets an urgent case.
Mock data only. The links are public: anyone who has one can open the trace.
"""

import json
import os
import time

from langsmith import Client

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
    if os.environ.get("LANGSMITH_TRACING") != "true" or settings().llm_mode != "live":
        raise SystemExit("Set LANGSMITH_TRACING=true, LANGSMITH_API_KEY and LLM_MODE=live")
    client, stamp = Client(), int(time.time())
    script = ["key:1", "The AC is not cooling. How much will the repair cost?",
              "Next to Green Park metro station", "Yes, that is fine"]  # fmt: skip
    setup.reset_all()
    run(f"trace-success-{stamp}", script)

    setup.reset_all()
    settings().azure_openai_deployment = "deployment-that-does-not-exist"
    settings().openai_api_key = ""  # no backup either
    run(f"trace-failed-{stamp}", script)

    client.flush()
    links = {
        "successful": share(client, f"trace-success-{stamp}"),
        "failed": share(client, f"trace-failed-{stamp}"),
    }
    print(json.dumps(links, indent=2))
    (ROOT / "docs" / "langsmith_traces.json").write_text(json.dumps(links, indent=2) + "\n")


if __name__ == "__main__":
    main()
