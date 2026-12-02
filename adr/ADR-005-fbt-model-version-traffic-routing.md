# ADR-005: Automated traffic routing between FBT model versions: sticky per-user routing in the engine

- **Status:** Accepted
- **Date:** 2026-12-02
- **Use case:** "Frequently bought together" widget at checkout (Session 2, revision 2)
- **Diagram:** [Frequently Bought Together Flow](../diagrams/Frequently%20Bought%20Together%20Flow.drawio), page 5

## Context

Every night Airflow builds a new co-purchase table version (v42), while production serves v41.

- **Today:** the new table replaces the old one with an atomic switch. A bad version reaches 100% of checkouts at once, and nobody can tell whether a new version actually helps.
- **Constraints:** checkout never waits for the widget; widget P95 ≤ 150 ms; 6 pods at the 1000 RPS load-test target.
- **What a version is:** each version is just a set of keys in Feast, not a separate model server.

## Options

| | **A. Sticky per-user routing in the Recommendation Engine + rollout controller** | **B. Service-mesh weights (Istio / Gateway API) between two deployments** | **C. Model-server canary (KServe `canaryTrafficPercent`)** |
|---|---|---|---|
| Unit of routing | User: `hash(userId + salt) mod 100` | Request | Request |
| Same customer, same widget? | Yes | No, the version can change between page loads | No |
| Clean A/B comparison | Yes, groups are disjoint | Polluted by users who see both | Polluted |
| Extra infrastructure | None: one config file + an Airflow controller DAG | A mesh, plus a second deployment per version | KServe, plus the table served from a model server |
| Rollback | Config write, < 1 min, no deploy | Weight change | Weight change |
| Fits | Versions that are *data* (tables, embeddings) | New *code* or containers | Model *servers* (e.g. a neural ranker) |

## Decision

**Option A** for table versions.

- **Stages:** shadow → 5% → 25% → 50% → 100%, advanced by an Airflow controller every 15 min.
- **Inputs:** Prometheus latency, error and fallback metrics, and the `rec-events` business metrics, all split by `model_version`.
- **Rollback:** automatic when a hard guardrail fails on 2 checks in a row.
- **Engine code releases** use Argo Rollouts canaries on GKE with the same Prometheus checks (B's idea, applied where it fits).
- **One change at a time:** never a new table and new code together.

## Consequences

- **Positive:**
  - A bad version reaches at most 5% of users for at most about 30 min.
  - Every version proves itself on real traffic (attach rate, checkout conversion) before it is promoted.
  - No new serving infrastructure.
- **Negative:**
  - The engine owns routing logic, so it needs tests.
  - Shadow mode doubles Feast reads (about +3 ms).
  - A rollout takes about 4–5 days, so at most one candidate can be in flight. Nightly builds that arrive mid-rollout are queued, and the newest replaces the queued one.
- **Revisit when:**
  - FBT moves to a learned model served by a model server (then C).
  - Many models need rollouts, so a shared experimentation platform pays off.
