# ADR-006: A thin internal LLM Gateway with health-check failover (Groq → Qwen on the private GPU cluster)

- **Status:** Accepted
- **Date:** 2026-12-11
- **Use case:** Internal Operations Assistant (Session 5 deployment view)
- **Diagram:** [Internal Ops Assistant Deployment](../diagrams/Internal%20Ops%20Assistant%20Deployment.drawio)

## Context

Three things call language models:
- the Query (RAG) Service, to rewrite, generate and guard;
- the Ingestion Service, to scan new documents for injection text.

**Constraints:**
- All data and model endpoints must stay in-country (PDPL).
- The primary provider, Groq's KSA region, is outside our control and can go down.
- An in-country GPU (1× H100) already exists, because the guard model is self-hosted (Session 4).
- **Load:** peak about 1 question per second; P95 ≤ 4 s.

## Options

| | **A. Each service calls the provider SDK directly** | **B. Thin LLM Gateway, 2 adapters, health-check failover** | **C. Full multi-adapter gateway platform** |
|---|---|---|---|
| Provider change | Edit and redeploy every caller | New adapter + config; callers untouched | Same as B |
| Outage of Groq | Every caller fails | Failover to Qwen on our GPU in < 30 s | Same, plus cost-based routing |
| Residency control | Each service holds keys and endpoints | One egress point with an in-country allow-list | Same as B |
| Cost to build and run | None | One small stateless service, 2 replicas | A platform team: semantic cache, quotas, many vendors |

## Decision

**Option B.**
- **Roles, not vendors:** services request a role (`generate`, `rewrite`, `guard`). The gateway maps each role to a model per adapter. Roles fail over to Qwen3-32B; `guard` always runs locally on gpt-oss-safeguard-20b.
- **Health check:**
  - an active probe every 10 s, plus the error rate on real calls;
  - Prometheus raises an alarm on Grafana, and a circuit breaker opens;
  - the gateway fails back after 5 healthy minutes.
- **The fallback model shares the guard model's GPU,** so failover needs no idle hardware.
  - **Memory:** Qwen weights 33 GB + KV cache 20 GB + guard 13 + 4 GB + runtime 10 GB fit in 80 GB.
  - **Cap:** prompts are capped at 6k tokens (8k `max_model_len`).

## Consequences

- **Positive:**
  - A Groq outage becomes slower answers (P95 ≤ 6 s), not no answers.
  - A provider change touches one component.
  - All model traffic is audited and metered in one place.
- **Negative:**
  - The gateway is one more hop (a few ms) and must itself run 2 replicas.
  - Qwen's answer quality differs from GPT-OSS 120B, so the 100-question evaluation set must also pass on Qwen before it counts as a fallback.
- **Revisit when** a second AI app goes live, or LLM spend needs per-app quotas. Then grow toward Option C.
