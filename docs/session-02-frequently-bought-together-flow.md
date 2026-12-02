# Session 2: Use-case flow view: "Frequently bought together" at checkout

**Diagram:** [Frequently Bought Together Flow.drawio](../diagrams/Frequently%20Bought%20Together%20Flow.drawio). Open it in [app.diagrams.net](https://app.diagrams.net), or open the `.drawio.html` export in a browser. It has five pages:
1. Real-time path
2. Background path
3. Rejected Option B
4. Options and checks
5. Automated traffic routing between model versions (revision 2)

**Decision records:** [ADR-002](../adr/ADR-002-fbt-precomputed-copurchase-vs-realtime-vector-search.md), [ADR-005](../adr/ADR-005-fbt-model-version-traffic-routing.md)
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
  - **A/B switch:** a hash(userId) flag. It's a config setting, not a new system. Revision 2 expands it into automated routing between model versions, see below.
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

## Revision 2: automated traffic routing between model versions

Review feedback asked to expand on automated traffic routing between model versions. **Diagram page 5** shows it, and [ADR-005](../adr/ADR-005-fbt-model-version-traffic-routing.md) records the decision.

**What a "model version" is here:** each nightly run produces a new co-purchase table, for example v42. The production table is v41. Both live side by side in Feast under versioned keys (`fbt:v41:{item}`, `fbt:v42:{item}`), and each is registered in MLflow. A new version must earn its traffic instead of replacing the old one overnight.

**1. Routing on the request path** (inside the Recommendation Engine, costs < 1 ms):
- **Version router:** `bucket = hash(userId + salt) mod 100`. With weights `{v41: 95, v42: 5}`, buckets 0–94 read v41 and buckets 95–99 read v42.
- **Sticky per user:** a customer always sees the same version, so the two groups can be compared cleanly. A new salt per rollout means the same customers aren't always the test group.
- **Weights live in a versioned rollout config,** hot-reloaded every 30 s. Changing traffic is a config write, not a deploy.
- **Every response is tagged with `model_version`.** The E-commerce Service copies it into the `rec-events` topic (impression, click, add-to-cart), so every metric can be split by version.

**2. Rollout stages:**

| Stage | Weight on v42 | Leaves the stage when |
|---|---|---|
| 0. Offline gate | 0% | Airflow validated v42: ≥ 95% of SKUs covered, ≤ 30% of pairs changed vs v41. MLflow alias `candidate`. |
| 1. Shadow | 0% shown | 24 h. v42 is read and merged too but not shown, to compare latency, errors and overlap@6. |
| 2. Canary | 5% | ≥ 24 h **and** ≥ 50k impressions per version |
| 3. Canary | 25% | ≥ 24 h |
| 4. Half | 50% | ≥ 48 h, so a weekday and a weekend day are both covered |
| 5. Promote | 100% | MLflow alias `production` → v42. v41 is kept 7 days as the rollback target. |

**3. Automated analysis** (the rollout controller is an Airflow DAG that runs every 15 min):
- **Inputs:** Prometheus (P95, error rate and fallback rate per `model_version`) and the `rec-events` aggregates (attach rate, add-to-cart, checkout conversion per version).
- **Hard guardrails** (any fail = rollback):
  - widget P95 ≤ 150 ms
  - errors ≤ 0.5%
  - fallback rate ≤ 2%
  - checkout conversion not lower than the control (v41) by more than 0.5 percentage points
- **Success metric** (needed to advance): attach rate no worse than the control by more than 2% (*non-inferior*), at 95% confidence.
- **Outcomes:**
  - **ADVANCE:** the stage's minimum time and sample are reached and every check passes, so the controller raises the weight.
  - **HOLD:** not enough data yet, or an inconclusive result. Stay at the current weight and check again in 15 min.
  - **ROLLBACK:** a hard guardrail fails on 2 checks in a row. Weight v42 → 0 within a minute (config write, no deploy), MLflow tag `rejected`, and Alertmanager notifies Slack / Teams.

**Code releases are routed separately.** A new Recommendation Engine *image* rolls out as a GKE canary with Argo Rollouts (1 of 6 pods → 3 → 6) and the same Prometheus checks. **One change at a time:** never ship a new table version and new engine code together, or a bad result can't be traced to either.

**Why route by user and not by request?** A service-mesh weight (for example Istio 95/5) picks a version *per request*. One customer would then see two different widgets in one session, and the A/B comparison gets polluted. Hashing the userId keeps each customer in one group. Both versions are only keys in Feast, so the same 6 pods serve both: no second deployment and no extra cost.

**Blast radius:** at the 5% canary, about 50 of the 1000 RPS reach v42. A bad version is caught within 2 checks (30 min) and removed in under a minute. Checkout itself never depends on the widget.

**Cost:** shadow mode reads Feast twice per request (about +3 ms, still far inside the 70 ms headroom). Two table versions take 2 × 24 MB.

```yaml
# rollout/fbt.yaml: the controller writes `weights`; the engine only reads them
model: fbt-copurchase
control: v41
candidate: v42
assignment: {key: user_id, salt: "fbt-v42", buckets: 100}   # sticky per user
weights: {v41: 95, v42: 5}
stages:
  - {name: shadow,  weight: 0,   min_hours: 24}
  - {name: canary,  weight: 5,   min_hours: 24, min_impressions: 50000}
  - {name: canary,  weight: 25,  min_hours: 24}
  - {name: half,    weight: 50,  min_hours: 48}
  - {name: promote, weight: 100}
check_every: 15m
guardrails:              # any one fails on 2 checks in a row → rollback
  p95_ms: 150
  error_rate: 0.005
  fallback_rate: 0.02
  checkout_conversion_drop_pp: 0.5
success:                 # needed to advance
  attach_rate_vs_control: -0.02      # non-inferior
  confidence: 0.95
on_rollback: {set_weights: {v41: 100, v42: 0}, mlflow_tag: rejected, notify: [slack, teams]}
keep_previous_days: 7
```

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
