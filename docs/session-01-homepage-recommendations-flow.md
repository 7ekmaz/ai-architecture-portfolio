# Session 1: Use-case flow view: homepage recommendations for a returning user

**Diagram:** [Homepage Recommendations Flow.drawio](../diagrams/Homepage%20Recommendations%20Flow.drawio). Open it in [app.diagrams.net](https://app.diagrams.net), or open the `.drawio.html` export in a browser. Page 1 shows the chosen option, page 2 the rejected one, and page 3 the automated feature drift checks (revision 2).
**Decision records:** [ADR-001](../adr/ADR-001-precomputed-topk-vs-realtime-vector-search.md), [ADR-004](../adr/ADR-004-automated-feature-drift-gate-at-ingestion.md)

**Scenario.** A known customer opens the Noon/Amazon-style app. The homepage shows 20 personalized products. Target: **P95 ≤ 150 ms server side**. The homepage must still render when ML is down.

## Two paths, kept apart

- **Real-time request path** (the user is waiting): Channel → API Gateway → E-commerce service → Recommendation engine. The engine reads (a) the **precomputed top-200 candidates** from the CDP and (b) **fresh session features** from the online feature store, in parallel. It re-ranks them to 20 and filters out items already bought or out of stock. The E-commerce service then hydrates the product cards from its catalog cache. If the engine misses its 100 ms timeout, the page falls back to the *popular-in-segment* list.
- **Background path** (nobody waits):
  - *Streaming, seconds:* Operational DB → **CDC** (reads the DB log, never queries it) → **Kafka** → **Flink** → online and offline feature store.
  - *Batch, nightly/hourly:* **Airflow** builds the training set, retrains the ranker, batch-scores active users, and writes top-200 per user plus segment fallbacks to the **CDP**.

## Options compared

| | **A. Precomputed top-K + real-time re-rank (chosen)** | **B. Real-time Vector DB query per request** |
|---|---|---|
| Latency (P95) | ~85 ms (key lookups only) | ~135–165 ms; ANN tail latency grows with load |
| Cost | Compute once per user per night, off-peak | Vector DB and embedding model sized for Ramadan peak, 24/7 |
| Operational DB load | Zero (CDC) | Zero (CDC), but adds a hard runtime dependency |
| Freshness | Candidates up to 1 h old; session features fix the ranking | Reacts to the last click |

**Decision: A.** It meets P95 with 65 ms of headroom, it's the cheapest, and the fallback keeps the homepage up. Its staleness weakness is covered by Flink session features. **Revisit B** if the catalog changes hourly, or if an A/B test shows session-aware retrieval adds enough CTR to pay for it.

## Over-engineering check (against the high-level view)

- **Missing:**
  - **Clickstream collector**: views and clicks never reach the DB, so CDC can't capture them.
  - **Model registry** (MLflow).
  - **Catalog cache** in the E-commerce service.
  - **Monitoring** of CTR and top-K staleness. Added in revision 2, together with the drift checks below.
- **Not needed:**
  - **WhatsApp**: it belongs to a different use case.
  - **Vector DB**: nothing needs real-time similarity search here, and the batch job can do ANN in memory.
  - **Flink** is justified *only* because session freshness matters. Without that, hourly Airflow would be enough.

## Latency budget (P95)

| Hop | Gateway + TLS | Route | Call recs | CDP ∥ feature store | Re-rank | Hydrate | Return | **Total** |
|---|---|---|---|---|---|---|---|---|
| ms | 10 | 5 | 5 | 10 | 30 | 15 | 10 | **85**, plus 65 headroom = **150** |

**Assumptions:**
- 1M daily active users × 3 homepage loads ≈ 35 QPS on average, about 350 QPS at a Ramadan peak (10×).
- Top-K storage: 1M × 200 IDs × 8 B ≈ 1.6 GB, which fits in memory. That's why a key lookup is cheap.

## Revision 2: automated checks for feature distribution shifts during ingestion

Review feedback asked for automated checks for feature distribution shifts during ingestion. **Diagram page 3** shows them, and [ADR-004](../adr/ADR-004-automated-feature-drift-gate-at-ingestion.md) records the decision.

**Rule:** every place data enters the ML system is checked before it can reach a model or a customer.

| Check point | When | What is checked | If it fails |
|---|---|---|---|
| **① Streaming** (inside the Flink job) | every event + every 15-min window | Per event: schema, types, nulls, value ranges. Per window: mean, p95, null %, category shares, and PSI against the reference profile. | Invalid events go to the `features.dlq` Kafka topic, never to the feature store. Prometheus alert: PSI > 0.25 for 1 h, or DLQ > 1% of events. |
| **② Batch** (nightly Airflow DAG) | before training **and** before the top-K is published | `validate_data`: data contract, row count ±30% vs the 7-day average, freshness < 2 h, null %. `drift_check`: PSI per feature, KS test for numeric features, label drift (CTR). | PASS / WARN / BLOCK, see below |
| **③ After serving** | daily | **Training–serving skew:** a 1% log of the features the engine actually used, compared with the offline values for the same user and time. **Concept drift:** recommendation CTR against its 4-week baseline. | Skew > 2% → alert. CTR down > 15% for 2 days while inputs look normal → retrain on a recent window. |

**The reference profile** is a set of per-feature histograms (10 quantile bins; top-50 values for categories) from the training data of the **current production model**. It is saved as an MLflow artifact of that training run. So drift always means "today's data vs what the live model learned from", not "today vs yesterday", which would let a slow drift pass unnoticed.

**Batch gate outcomes:**
- **PASS** (all PSI < 0.1): train → offline evaluation against production (NDCG@20) → register in MLflow → batch-score users → write top-200 to the CDP.
- **WARN** (any PSI 0.1–0.25): continue. The drift report is attached to the MLflow run and a Slack message goes out. The new model is published only if it beats production offline.
- **BLOCK** (PSI > 0.25 on a key feature, a schema break, or a volume anomaly): stop the DAG. Yesterday's top-K stays in the CDP, on-call is paged, and the data owner gets a ticket. An engineer can release the block with a written reason, which is logged in the MLflow run.

**Definitions:**
- **PSI** (Population Stability Index) = Σ (actual% − expected%) × ln(actual% / expected%) over the bins. Rule of thumb from credit-risk modelling: < 0.1 stable, 0.1–0.25 moderate shift, > 0.25 major shift.
- **KS test** (Kolmogorov–Smirnov) compares two numeric distributions. With millions of rows it flags even tiny, harmless shifts, so here KS can only **warn**; PSI decides a block.
- **Data drift** means the inputs change (Ramadan traffic, a new category). **Concept drift** means the link from inputs to clicks changes, even though the data looks normal (Session 3: customers moved from the app to the website, then to WhatsApp).

**Why block and not just alert?** A broken or shifted feed must not become tomorrow's model. The gate stops *promotion*, not the homepage: serving continues on the last good top-K, then on the popular-in-segment fallback.

**Tools** (from the course AD's observability stack):
- **Evidently** (open source) computes the PSI and KS reports inside the Airflow task.
- **Prometheus** alert rules route to Slack / Teams.
- **Grafana** holds the drift and CTR dashboards.
- **Cost:** one extra Airflow task (minutes per night), window statistics in the existing Flink job, and one DLQ topic. No new service.

```yaml
# drift_checks.yaml: read by the Airflow drift_check task and the Flink job
reference: mlflow://models/homepage-ranker@production/reference_profile.json
features:
  key: [category_affinity, price_band, views_30min, days_since_last_order, item_popularity_7d]
  ignore: [user_id, session_id]
psi: {bins: 10, categorical_top_n: 50, warn: 0.10, block: 0.25}   # block applies to key features
ks_test: {action: warn_only, p_value: 0.001, min_rows: 5000}
contract:
  row_count_vs_7d_avg: 0.30
  freshness_max_hours: 2
  max_null_pct: {default: 0.02, days_since_last_order: 0.10}
streaming: {window: 15m, alert: "psi > 0.25 for 1h or dlq_rate > 0.01"}
serving: {feature_log_sample: 0.01, skew_alert: 0.02, ctr_drop_alert: {pct: 0.15, days: 2}}
on_block: [stop_dag, keep_last_good_topk, page_oncall, ticket_data_owner]
override: {allowed: true, requires: written_reason, logged_to: mlflow_run}
```

<details><summary>Same flow as Mermaid (renders on GitHub)</summary>

```mermaid
sequenceDiagram
    autonumber
    participant CH as Channel (Web/App)
    participant GW as API Gateway
    participant EC as E-commerce Svc
    participant RE as Rec Engine
    participant FS as Feature Store
    participant CDP as CDP (top-K)
    participant AF as Airflow
    participant FL as Flink
    participant KF as Kafka
    participant CDC as CDC
    participant DB as Operational DB
    rect rgb(221, 244, 255)
    Note over CH,CDP: Real-time request path (P95 ≤ 150 ms)
    CH->>GW: GET /home (JWT)
    GW->>EC: route
    EC->>RE: GET /recs?user=u&k=20 (timeout 100 ms)
    par
        RE->>CDP: top-200 candidates(u)
    and
        RE->>FS: online session features(u)
    end
    RE->>RE: re-rank 200→20, filter
    RE-->>EC: 20 item IDs
    EC-->>CH: homepage (fallback: popular-in-segment)
    end
    rect rgb(255, 241, 224)
    Note over EC,DB: Background: streaming (seconds)
    EC->>DB: write order / cart
    DB->>CDC: WAL / binlog
    CDC->>KF: orders, cart topics
    CH--)KF: clickstream (MISSING collector)
    KF->>FL: consume
    FL->>FS: upsert online + offline features
    end
    rect rgb(243, 232, 255)
    Note over FS,AF: Background: batch (Airflow)
    AF->>FS: point-in-time training set
    AF->>RE: retrain + batch-score users
    AF->>CDP: write top-200 per user + segment fallback
    end
```
</details>
