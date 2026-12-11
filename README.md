# ai-architecture-portfolio

Deliverables from the **AI Architecture Design** course. Case study: *Marketing Automation System with AI & Agents*.

| Folder | Contents |
|---|---|
| [adr/](adr) | Architecture Decision Records |
| [capstone/](capstone) | Capstone project |
| [diagrams/](diagrams) | draw.io diagrams (`.drawio` + `.drawio.html` export) |
| [docs/](docs) | Notes and architecture documents |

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
