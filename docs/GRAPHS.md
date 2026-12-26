# Graphs as compiled

Drawn by LangGraph from the running code (`scripts/make_docs.py`).

## Whole day (`repair_agent/day.py`)

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	plan(plan)
	call_customer(call_customer)
	decision_agent(decision_agent)
	human_review(human_review)
	__end__([<p>__end__</p>]):::last
	__start__ --> plan;
	call_customer --> decision_agent;
	decision_agent -.-> __end__;
	decision_agent -.-> call_customer;
	decision_agent -.-> human_review;
	human_review --> decision_agent;
	plan -.-> call_customer;
	plan -.-> decision_agent;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```

## One call (`repair_agent/conversation.py`)

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	open_call(open_call)
	listen(listen)
	calling_agent(calling_agent)
	understand_reply(understand_reply)
	answer_faq(answer_faq)
	detail_agent(detail_agent)
	human_handoff(human_handoff)
	stop_calling(stop_calling)
	call_later(call_later)
	wrap_up(wrap_up)
	__end__([<p>__end__</p>]):::last
	__start__ --> open_call;
	answer_faq -.-> calling_agent;
	answer_faq -.-> detail_agent;
	call_later --> wrap_up;
	calling_agent -.-> detail_agent;
	calling_agent -.-> listen;
	calling_agent -.-> wrap_up;
	detail_agent -.-> listen;
	detail_agent -.-> wrap_up;
	human_handoff --> wrap_up;
	listen -.-> calling_agent;
	listen -.-> detail_agent;
	listen -.-> understand_reply;
	open_call -.-> listen;
	open_call -.-> wrap_up;
	stop_calling --> wrap_up;
	understand_reply -.-> answer_faq;
	understand_reply -.-> call_later;
	understand_reply -.-> calling_agent;
	understand_reply -.-> detail_agent;
	understand_reply -.-> human_handoff;
	understand_reply -.-> stop_calling;
	wrap_up --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```
