# Session 2: Use-case flow view: "Frequently bought together" at checkout

**Diagram:** [Frequently Bought Together Flow.drawio](../diagrams/Frequently%20Bought%20Together%20Flow.drawio). Open it in [app.diagrams.net](https://app.diagrams.net), or open the `.drawio.html` export in a browser. It has four pages:
1. Real-time path
2. Background path
3. Rejected Option B
4. Options and checks

**Decision record:** [ADR-002](../adr/ADR-002-fbt-precomputed-copurchase-vs-realtime-vector-search.md)
**Architecture baseline:** the course's high-level architecture and AD ([samehamin/ai-architecture-design-course](https://github.com/samehamin/ai-architecture-design-course)). Component names, SLOs and the training factory all come from it.

**Scenario.** A logged-in customer opens checkout with a phone in the cart. Under the cart, a widget shows 6 items that other customers bought with it, such as a case, a charger and a screen protector. Goal: a higher average order value without hurting checkout conversion or CSAT (course goal: 60% → 80%).

## Two paths, kept apart

- **Real-time request path** (the user is waiting): Channel → API VPN Gateway → E-commerce Service → Recommendation Engine → Feature Store (Feast) online.
  - The checkout page renders **first**. The widget lazy-loads as a separate, optional call, so checkout never waits for ML.
  - The engine multi-gets the precomputed complements for the cart items plus the user's price band. It merges and filters them and returns 6 IDs.
  - The E-commerce Service attaches the live price and stock. On a 60 ms timeout it shows a cached category list, or hides the widget.
- **Background path** (nobody waits):
  - *Streaming, in seconds:* E-commerce DB → Debezium (CDC) → Kafka → CDP sink.
  - *Batch, daily at 02:00:* an Airflow DAG starts a CPU pod (the course's "pod per run" training factory). It counts item pairs over 90 days of baskets (support, confidence, lift), drops same-category substitutes, adds category-level fallbacks, and validates the table against the current version. It then logs the run to MLflow, writes `item → top-20 complements` to Feast, and switches the version atomically.

## Options compared

| | **A. Precomputed co-purchase table in Feast (chosen)** | **B. Real-time Vector DB (Qdrant) query** | **C. SQL co-purchases per request** |
|---|---|---|---|
| P95 latency | ≈ 80 ms (key lookups) | ≈ 167 ms (ANN + rank 200) | seconds |
| Cost | 1 CPU job/day + 24 MB key-value table | Qdrant 24/7 with replicas + Flink re-embedding | DB scaled for analytics |
| Operational DB load | None from analytics (CDC) + 1 PK read | Same as A | **Heavy scans on the checkout DB** |
| Answer quality | True complements | *Similar* items (substitutes) | Same as A |
| New items | Category fallback until they sell | Covered immediately | Only after they sell |

**Decision: A.**
- It's the fastest and the cheapest option.
- It adds no load to the checkout DB.
- It gives the *right kind* of answer. Embedding similarity finds substitutes (another phone), not complements (its case).
- **Revisit B** when more than 30% of checkout carts contain items with no complements, or when a learned complement model beats co-occurrence in an A/B test.

## Over-engineering check (against the high-level view)

- **Missing:**
  - **`rec-events` Kafka topic** (impression, click, add-to-cart). The AD lists only cart, checkout, login, feedback and cdc.*, so attach rate can't be measured.
  - **A/B switch:** a hash(userId) flag in the E-commerce Service. It's a config setting, not a new system.
  - **Dual-write risk:** the E-commerce Service writes to the DB *and* publishes domain events. FBT reads orders only from `cdc.orders`, so no order is lost.
- **Not needed:**
  - **Vector DB and two-tower model:** they find similar items, not complements.
  - **Flink:** pair statistics change over days, and stock is checked live.
  - **WhatsApp, vLLM, guardrails:** this use case sends no messages and generates no text.
  - **CDP on the request path:** it's an analytical store.

## Latency budget (P95, widget call)

| Gateway + TLS | Route | Call engine | Feast multi-get | Merge + filter | Return | Price + stock | Response | **Total** |
|---|---|---|---|---|---|---|---|---|
| 15 | 5 | 5 | 10 | 10 | 5 | 20 | 10 | **80 ms** |

- **Widget target:** P95 ≤ 150 ms, which leaves 70 ms of headroom. The course SLO is P95 500 ms and P50 < 100 ms.
- **Capacity**, using Little's law (L = λW) at the course load-test target of 1000 RPS:
  - In flight: 1000 × 0.03 s ≈ 30 requests.
  - About 240 RPS per 2-vCPU pod at 60% utilization.
  - So 5 pods + 1 spare (N+1) = **6 pods**, which fits the AD plan of 3 nodes × 2 pods.
- **Assumption:** 100k active SKUs × 20 complements × 12 B ≈ 24 MB. It's keyed by product, so it doesn't grow with the number of customers.

<details><summary>Real-time path as Mermaid (renders on GitHub)</summary>

```mermaid
sequenceDiagram
    autonumber
    participant CH as Channel (Mobile/Web)
    participant GW as API VPN Gateway
    participant EC as E-commerce Service
    participant DB as E-commerce DB
    participant RE as Recommendation Engine
    participant FS as Feature Store (Feast online)
    participant KF as Kafka
    CH->>GW: GET /v1/checkout (JWT)
    GW->>EC: route
    EC->>DB: read cart, prices
    EC-->>CH: checkout page (never waits for recs)
    CH->>GW: GET /v1/recs/fbt?items=…
    GW->>EC: route
    EC->>RE: get FBT (timeout 60 ms)
    RE->>FS: multi-get complements(items) + user features
    FS-->>RE: top-20 per item + price band
    RE->>RE: merge, drop in-cart and substitutes, top 6
    RE-->>EC: 6 item IDs
    EC->>DB: price + stock (cache first, 1 PK query)
    EC-->>CH: widget JSON (fallback: category list / hide)
    CH->>EC: impression / click / add-to-cart
    EC--)KF: rec-events (MISSING topic)
```
</details>
