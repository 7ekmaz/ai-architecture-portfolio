# ADR-004: Automated feature drift checks at ingestion, with a blocking gate before promotion

- **Status:** Accepted
- **Date:** 2026-12-02
- **Use case:** Homepage recommendations (Session 1, revision 2)
- **Diagram:** [Homepage Recommendations Flow](../diagrams/Homepage%20Recommendations%20Flow.drawio), page 3

## Context

The ranker is retrained nightly from features that arrive two ways: streaming (CDC → Kafka → Flink) and batch (Airflow).

- **No checks today.** Nothing verifies that today's features look like the data the production model learned from.
- **What can go wrong:**
  - A broken upstream feed, for example a column that suddenly becomes 40% null after an app release.
  - A real shift, such as Ramadan traffic or a new category.
- **The risk:** either one can silently produce a worse model, which then writes the top-K for every user.
- **The constraint:** the homepage must keep rendering even when ML is down (page 1).

## Options

| | **A. Dashboards + alerts only** | **B. Checks at every entry point + a blocking gate before promotion** | **C. A separate real-time drift service** |
|---|---|---|---|
| How | Grafana panels on feature statistics; someone looks when alerted. | Stream checks in the existing Flink job; `validate_data` + `drift_check` tasks in the Airflow DAG, with PASS / WARN / BLOCK; skew and CTR checks after serving. | A dedicated service scores every event against the reference in real time. |
| Stops a bad model? | No. The bad model is already live by morning. | **Yes.** BLOCK stops training and publishing; serving keeps the last good top-K. | Yes, but serving doesn't need second-level detection for a nightly model. |
| New infrastructure | None | One Airflow task, Flink window statistics, one DLQ topic, Evidently (a library) | A new service to deploy, scale and run on-call for |
| False alarms | People learn to ignore them | WARN band (PSI 0.1–0.25) and KS = warn-only keep blocks rare | Same problem, at higher volume |

## Decision

**Option B.** Check where data enters, and block *promotion* (not serving) when a key feature shifts a lot (PSI > 0.25) or the data contract breaks.

- **Reference:** histograms from the training data of the current production model, stored in MLflow with that model.
- **Thresholds:** in `drift_checks.yaml`, so they are tuned without a deploy.

## Consequences

- **Positive:**
  - A bad feed can't become tomorrow's model.
  - Every training run carries a drift report in MLflow.
  - Concept drift (CTR down while inputs look normal) triggers a retrain instead of waiting for the next schedule.
- **Negative:**
  - The thresholds need tuning in the first weeks; expect some false WARNs.
  - A BLOCK means one more day of stale top-K, mitigated by Flink session features.
  - The engineer override must be reviewed so it doesn't become a habit.
- **Revisit when:**
  - The model is retrained more often than hourly, so a separate streaming drift service (Option C) starts to pay off.
  - Overrides happen more than twice a month, which means the thresholds are wrong.
