# ai-architecture-portfolio

Deliverables from the **AI Architecture Design** course. Sessions 1 and 2 use the course case study, *Marketing Automation System with AI & Agents*. Sessions 4 and 5 and the capstone use the *Internal Operations Assistant*.

## Capstone: Internal Operations Assistant

An assistant for 300 employees of an online store. It answers policy questions in Arabic and English with the source, looks up orders and invoices, and never changes anything without a person's approval.

[![Watch the demo video](poc/demo/demo-video.jpg)](poc/demo/demo-video.mp4)

| Deliverable | File |
|---|---|
| Demo video in English (3:59) | [demo-video.mp4](poc/demo/demo-video.mp4) (if the player does not open, use "Download raw file") · [script](poc/demo/demo-script.md) |
| Demo video in Arabic (3:55) | [demo-video-ar.mp4](poc/demo/demo-video-ar.mp4), with English captions · [script](poc/demo/demo-script-ar.md) |
| Architecture document (8 pages, sections A to E) | [architecture-document.pdf](capstone/architecture-document.pdf) |
| Walkthrough slides (10) | [walkthrough-slides.pdf](capstone/walkthrough-slides.pdf) |
| C1 Context | [drawio](diagrams/capstone-c1-context.drawio) · [PNG](diagrams/capstone-c1-context.png) · [SVG](diagrams/capstone-c1-context.svg) |
| C2 Service Deployment | [drawio](diagrams/capstone-c2-service-deployment.drawio) · [PNG](diagrams/capstone-c2-service-deployment.png) · [SVG](diagrams/capstone-c2-service-deployment.svg) |
| C3 Dual-Path | [drawio](diagrams/capstone-c3-dual-path.drawio) · [PNG](diagrams/capstone-c3-dual-path.png) · [SVG](diagrams/capstone-c3-dual-path.svg) |
| Agentic hooks for Round 2 | [drawio](diagrams/capstone-agentic-hooks.drawio) · [PNG](diagrams/capstone-agentic-hooks.png) · [SVG](diagrams/capstone-agentic-hooks.svg) |
| Decisions | [ADR-003](adr/ADR-003-no-llm-tool-access-deterministic-tool-gateway.md) tools · [ADR-006](adr/ADR-006-llm-gateway-with-health-check-failover.md) LLM Gateway · [ADR-007](adr/ADR-007-hybrid-search-from-day-one.md) hybrid search · [ADR-008](adr/ADR-008-writes-wait-for-a-person-as-a-database-row.md) approvals |
| Working version and 10 test cases | [poc/](poc) |

Run it with Python 3.9 or newer. There is nothing to install and no key to set:

```
python poc/run.py              # then open http://127.0.0.1:8000
python poc/evals/run_evals.py  # the 10 test cases and the release gate
```

All the capstone diagrams use the same component names, and [check_architecture.py](poc/evals/check_architecture.py) checks this on every push.

## Folders

| Folder | Contents |
|---|---|
| [adr/](adr) | Architecture Decision Records |
| [capstone/](capstone) | Capstone document and slides |
| [diagrams/](diagrams) | draw.io diagrams (`.drawio`, with a PNG and SVG or an HTML export) |
| [docs/](docs) | Notes for each session |
| [poc/](poc) | Working version of the capstone, its test cases and the demo videos |

## Session 1: Use-case flow view

- Diagram: [Homepage Recommendations Flow](diagrams/Homepage%20Recommendations%20Flow.drawio) (3 pages: chosen option, rejected option, automated feature drift checks)
- Notes: [session-01-homepage-recommendations-flow.md](docs/session-01-homepage-recommendations-flow.md)
- Decision: [ADR-001: Precomputed top-K vs real-time vector search](adr/ADR-001-precomputed-topk-vs-realtime-vector-search.md)
- Revision 2 (review feedback): [ADR-004: Automated feature drift checks at ingestion, with a blocking gate](adr/ADR-004-automated-feature-drift-gate-at-ingestion.md)

## Session 2: Use-case flow view: "Frequently bought together" at checkout

- Diagram: [Frequently Bought Together Flow](diagrams/Frequently%20Bought%20Together%20Flow.drawio) (5 pages: real-time path, background path, rejected option, options and checks, traffic routing between model versions)
- Notes: [session-02-frequently-bought-together-flow.md](docs/session-02-frequently-bought-together-flow.md)
- Decision: [ADR-002: Precomputed co-purchase table vs real-time vector search](adr/ADR-002-fbt-precomputed-copurchase-vs-realtime-vector-search.md)
- Revision 2 (review feedback): [ADR-005: Automated traffic routing between model versions](adr/ADR-005-fbt-model-version-traffic-routing.md)
- Built on the course's high-level architecture: [samehamin/ai-architecture-design-course](https://github.com/samehamin/ai-architecture-design-course)

## Session 4: Enterprise RAG: Internal Operations Assistant (with tools)

- Diagram: [Internal Ops Assistant RAG](diagrams/Internal%20Ops%20Assistant%20RAG.drawio) (Path A offline ingestion + Path B online inference)
- Notes (submission, ≤ 1.5 pages): [session-04-internal-ops-assistant-rag-submission.md](docs/session-04-internal-ops-assistant-rag-submission.md)
- Notes (detailed version): [session-04-internal-ops-assistant-rag.md](docs/session-04-internal-ops-assistant-rag.md) (3 trade-off decisions, feasibility and over-engineering check, guardrail config)
- Decision: [ADR-003: The LLM gets no tools; a deterministic Tool Gateway runs lookups](adr/ADR-003-no-llm-tool-access-deterministic-tool-gateway.md)

## Session 5: Service deployment architecture and multi-turn context engineering

- Diagram: [Internal Ops Assistant Deployment](diagrams/Internal%20Ops%20Assistant%20Deployment.drawio) (builds on the Session 4 diagram, with the same component names)
- Notes (one page): [session-05-internal-ops-assistant-deployment.md](docs/session-05-internal-ops-assistant-deployment.md) (deployment view, four-perspective review, chat history and query rewriting, Day-1 vs scale-up)
- Decision: [ADR-006: A thin LLM Gateway with health-check failover](adr/ADR-006-llm-gateway-with-health-check-failover.md)
