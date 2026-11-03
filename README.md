# ai-architecture-portfolio

Deliverables from the **AI Architecture Design** course. Case study: *Marketing Automation System with AI & Agents*.

| Folder | Contents |
|---|---|
| [adr/](adr) | Architecture Decision Records |
| [capstone/](capstone) | Capstone project |
| [diagrams/](diagrams) | draw.io diagrams (`.drawio` + `.drawio.html` export) |
| [docs/](docs) | Notes and architecture documents |

## Session 1: Use-case flow view

- Diagram: [Homepage Recommendations Flow](diagrams/Homepage%20Recommendations%20Flow.drawio)
- Notes: [session-01-homepage-recommendations-flow.md](docs/session-01-homepage-recommendations-flow.md)
- Decision: [ADR-001: Precomputed top-K vs real-time vector search](adr/ADR-001-precomputed-topk-vs-realtime-vector-search.md)

## Session 2: Use-case flow view: "Frequently bought together" at checkout

- Diagram: [Frequently Bought Together Flow](diagrams/Frequently%20Bought%20Together%20Flow.drawio) (4 pages: real-time path, background path, rejected option, options and checks)
- Notes: [session-02-frequently-bought-together-flow.md](docs/session-02-frequently-bought-together-flow.md)
- Decision: [ADR-002: Precomputed co-purchase table vs real-time vector search](adr/ADR-002-fbt-precomputed-copurchase-vs-realtime-vector-search.md)
- Built on the course's high-level architecture: [samehamin/ai-architecture-design-course](https://github.com/samehamin/ai-architecture-design-course)
