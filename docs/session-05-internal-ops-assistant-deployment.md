# Session 5: Internal Ops Assistant, deployment and multi-turn context

**Builds on Session 4:** same use case, same component names; ★ = new. **Business numbers:** 300 employees, ≈ 6,000 questions/day (peak ≈ 1/s), P95 ≤ 4 s, 120k chunks. **ADR-006:** LLM Gateway.

## 1. Deployment view (see diagram)
★ Ingestion Service (workers 0 → 4 from a job queue) · ★ Query (RAG) Service (2 stateless replicas) · ★ shared Embedding Service · Object Storage · Vector DB (Qdrant) · ★ Chatbot DB (company PostgreSQL, keyed by `conversation_id`) · ★ LLM Gateway (Provider Adapters): Groq KSA region primary, ★ Qwen3-32B on an in-country GPU cluster as health-check failover · ★ Rule-based Fallback for Vector DB outages.

## 2. Four perspectives
- **Security.**
  - **PII:** the Data Engineering team hashes it on write (Airflow) before Object Storage. Scans can't be hashed upstream, so a PII scanner runs after OCR, and any hit goes to human review. Runtime masking only for tool results, answers and stored turns.
  - **Residency:** everything is in-country, model endpoints included; the gateway is the only path to models.
- **Performance.**
  - **Why split:** a full re-index (OCR + 120k chunks, about 1 h on every core) would starve the 4 s query SLA inside one box. So Ingestion scales from its queue and Query keeps fixed replicas.
  - **Shared embedding:** both paths need the *same* model, so one service with one pinned version runs a warm online pool and a batch pool (0 → 6).
  - **VRAM (one H100, 80 GB):** Qwen weights 33 + KV cache 20 + guard 13 + guard KV 4 + runtime 10 GB. KV costs ≈ 0.25 MB per token, so an 8k-token cap = 2 GB per request = 10 in flight, against about 5 needed at failover peak. A native 32k window = 8 GB per request, hence a 6k-token prompt cap.
- **Availability.**
  - **Vector DB down:** a circuit breaker sends policy questions a fixed, token-free reply. Lookups and small talk keep running.
  - **Groq down:** a 10 s health check plus the error rate raise a Grafana alarm; the gateway fails over to Qwen in < 30 s (P95 ≤ 6 s).
- **Evolution.** Other AI apps reuse the versioned `/v1/embed` API. Services request a *role* (`generate`, `rewrite`, `guard`), never a vendor, so changing provider means a new adapter plus config, not a Query Service rewrite.

## 3. Multi-turn context engineering
- **History: hybrid.**
  - **Window:** last **6 turns** verbatim + a rolling summary of older turns (≤ **300 tokens**, async, GPT-OSS 20B).
  - **Slots:** `order_id`, `customer_id` and the cited policy are never summarised.
  - **Why:** short chats (6 turns or fewer, the common case) get no summary, so no wasted tokens and no lost meaning. Long chats stay at about 2k tokens of history.
- **Rewriting and conflicts.**
  - **Rewrite:** the Query Rewriter reads the history as text and returns typed sub-queries. Only those standalone strings are embedded, never the transcript.
  - **Policy + lookup in one turn** (*"Is order 123 late, and can I refund the delivery fee?"*): `get_order_status(123)` via the Tool Gateway runs **in parallel** with "delivery-fee refund rules for late orders" via embed → Qdrant → Reranker. Then **one** LLM call gets both results, tagged as data, and the Output Safeguard runs once.
  - **Conflicts:** an explicit correction overwrites its slot. An ambiguous reference gets a clarification question, with no retrieval. The cross-encoder scores each sub-query's chunks against its own string, because similarity has no separator.

## 4. Bonus: Day 1 vs scale-up
- **Full multi-adapter gateway:** Day 1 is a thin gateway, 2 adapters. *Trigger:* a second AI app goes live.
- **3-node Qdrant cluster:** Day 1 is one node + snapshots. *Trigger:* > 2 outages a quarter or > 5M vectors.
