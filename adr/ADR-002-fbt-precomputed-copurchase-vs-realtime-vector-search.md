# ADR-002: Precomputed co-purchase table for "Frequently bought together" at checkout

- **Status:** Accepted
- **Date:** 2026-11-04
- **Use case:** "Frequently bought together" (FBT) widget at checkout (Marketing Automation System)
- **Diagram:** [Frequently Bought Together Flow](../diagrams/Frequently%20Bought%20Together%20Flow.drawio)

## Context

At checkout, show 6 items that are often bought together with the items in the cart.

- **Latency:** widget P95 ≤ 150 ms. The course SLO is P95 500 ms and P50 < 100 ms; we keep a tighter budget because the widget sits on the checkout page.
- **Availability:** checkout (course SLO 99.8%) must never depend on recommendations.
- **Load:** the course load-test target is 1000 RPS. The operational (E-commerce) DB must not serve analytical queries.
- **Data:** orders reach the CDP through Debezium (CDC) → Kafka. Airflow and the GKE training cluster (pod per run) are already in the architecture.

## Options

| | **A. Precomputed co-purchase table in Feast online** | **B. Real-time Vector DB (Qdrant) query** | **C. SQL co-purchases per request** |
|---|---|---|---|
| How | A daily Airflow job counts item pairs in 90 days of baskets (support, confidence, lift) and writes item → top-20 complements to Feast. At request time: key lookups, merge, filter. | Embed the cart (mean of item vectors), ANN top-200 in Qdrant, rank with features. | Aggregate order history with SQL on every checkout. |
| P95 latency | ≈ 80 ms | ≈ 167 ms | Seconds |
| Cost | 1 CPU job/day, 24 MB key-value table | Qdrant 24/7 with replicas, Flink keeping item vectors fresh | DB sized for analytical load |
| Operational DB load | None from analytics; 1 PK read for price and stock | Same as A | Heavy scans on the checkout DB |
| Answer quality | Complements (bought together) | Similar items (substitutes) | Complements |
| Failure mode | Category fallback list or hide the widget | Same, but more parts to fail | Slow DB slows checkout |

## Decision

**Option A.**
- It is the fastest and cheapest option.
- It keeps analytics off the checkout DB.
- It returns the right kind of item. Embedding nearest neighbours are substitutes, not complements.

## Consequences

- **Positive:**
  - The request path contains only key lookups plus one primary-key read.
  - A plain CPU job builds the table; no GPU or vector DB is needed.
  - The table is keyed by product (≈ 24 MB), so it does not grow with the number of users.
- **Negative:**
  - The table is up to 1 day old.
  - New items get only category-level complements until they have sales.
- **Follow-ups:**
  - Add a `rec-events` Kafka topic so attach rate can be measured.
  - Add an A/B flag in the E-commerce Service.
- **Revisit when:** more than 30% of checkout carts contain items with no complements, or a learned complement model beats co-occurrence in an A/B test.
