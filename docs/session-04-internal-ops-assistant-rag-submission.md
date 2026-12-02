# Session 4: Internal Operations Assistant (RAG + tools)

**Scenario #4.** Ops and customer-care staff ask about SOPs, refund exceptions, SLAs and escalation paths, and look up orders and customers.
- **Constraints:** internal only (VPN + SSO); all data in-country (PDPL).
- **Assumptions:** 3,000 documents ≈ 120k chunks, about 1% change per day, 300 employees, about 6,000 questions a day, target P95 ≤ 4 s.

**Diagram:** Internal Ops Assistant RAG. Path A (offline ingestion) and Path B (online inference) share only the Vector DB: A writes it, B only reads it.

## 1. Parsing, chunking and sync
- **Chunking:** heading/paragraph chunks of 300–500 tokens with 15% overlap. Each chunk keeps its section path; FAQ pages get one Q&A per chunk.
  - *Rejected:* fixed 500-character windows, which cut rules mid-sentence.
  - *Rejected:* semantic chunking, an extra model pass per document for little gain on structured SOPs.
- **Sync:** every chunk carries `doc_id`, `version_hash`, `chunk_id`, `access_level` and `embed_model`.
  - **Update:** upsert the new chunks, then delete the old ones by `doc_id` + old hash, so there's never a gap.
  - **Delete:** by `doc_id`.
  - **Nightly reconciliation:** removes orphaned chunks.
  - **No crawler:** we own every source, so webhooks plus a nightly sync are enough.
- **Hard formats:** ask for the digital originals first, then OCR the rest with an in-country commercial API (Tesseract is weak on stamped Arabic scans). Pages with confidence < 0.85 go to human review and aren't indexed until checked.

## 2. Embedding compute and retrieval
- **Compute:** at the session's rates (about 6 chunks/s per CPU worker, about 60/s per GPU), the first 120k-chunk backfill takes 5.5 h on 1 CPU, 45 min on 8 CPU workers, or 35 min on 1 GPU. The daily change takes about 4 min on one CPU.
  - **Choice:** a job queue with CPU workers autoscaling from 1 to 8. A GPU would sit idle more than 99% of the time.
- **Consistency:** one pinned embedding model for both chunks and queries.
  - **Model change:** build `ops_kb_v2`, evaluate it, then swap the `ops_kb` alias. Rollback is instant.
- **Top-K:** K = 20, with an `access_level` filter inside the search, then a cross-encoder reranks to 5.
  - **Fallback:** if the best rerank score is < 0.35, the service answers "I don't know" without calling the LLM.
  - *Rejected:* K = 5 without a reranker misses answers ranked 6th to 11th.
  - *Rejected:* K = 50 sent to the LLM costs about 10× the tokens and buries the answer.
- **Automated check:** K, the threshold and the model are config values, tuned on a 100-question evaluation set (recall@20, answer correctness). The same set runs automatically before every alias swap or config change, and a drop of more than 2 points blocks it.

## 3. Cost control and the AI harness
- **Short-circuit:** an intent gate of rules plus a small classifier (about 10 ms on CPU) runs before anything expensive.
  - **Small talk and off-topic:** canned replies, before the safeguard, embedding, Vector DB or LLM run.
  - **Action requests:** refused, with a link to the ticket flow.
  - *Rejected:* an LLM router adds about 0.5 s and tokens to every message.
- **Two-way safeguard:** one self-hosted guard model runs twice.
  - **On the question:** prompt injection, jailbreak, PII.
  - **On the answer:** PII masking, grounding (the answer must cite a retrieved chunk), tone.
  - **Backstop:** regex for national IDs, IBANs and card numbers.
  - **Why not prompt-only:** rules in the system prompt live inside the model being attacked.
- **Tool breaches:** the LLM holds **no tools** (ADR-003). The intent gate picks a read-only lookup, and the Tool Gateway calls it with the employee's own token, masks PII and audits the call. A prompt injection can change the wording, never trigger an action.
- **Latency, P95 ≈ 2.9 s** (target 4 s):
  - safeguards: 2 × 400 ms
  - LLM: 1.8 s
  - retrieval + rerank: 0.2 s
  - the rest: < 0.1 s

## Feasibility and over-engineering check
- **MVP:**
  - **One modular monolith:** `api`, `ingestion`, `rag`, `tool-adapter` and `harness-config` modules.
  - **Storage:** one Qdrant node (120k × 1024-dim vectors ≈ 0.5 GB) plus object storage.
  - **Not yet:** hybrid search, GraphRAG, a semantic cache, a GPU pool, microservices.
- **Extract first:** the ingestion and embedding workers. Bursty, CPU-heavy OCR and re-embedding must not slow the latency-sensitive API.
- **Pushback:** *"Let the assistant issue refunds and cancel orders by itself."*
  - **Why not:** one injection or misread intent becomes money out of the company, with no human check.
  - **Instead:** the assistant drafts a refund ticket (order ID filled in, policy section cited) and a human approves it.
  - **Later:** a scoped write tool with confirmation and per-role limits.

## Bonus: Admin Guardrail Config (versioned YAML, changes without a redeploy)
```yaml
tone: {style: professional, language: match_user, max_words: 150}
grounding: {require_citation: true, min_rerank_score: 0.35, fallback: "I don't know. Please contact {policy_owner}."}
forbidden_topics: [other_employees_salaries, legal_advice, politics, competitor_pricing, credentials]
tools: {allow: [get_order_status, get_customer_summary], deny: ["*refund*", "*cancel*", "*delete*"], run_as: end_user_token}
pii: {block_in_query: [card_number], mask_in_answer: [phone, email, national_id, iban]}
```
