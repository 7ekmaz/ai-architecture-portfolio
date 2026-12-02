# Session 4: Internal Operations Assistant (RAG + tools)

**Diagram:** [Internal Ops Assistant RAG.drawio](../diagrams/Internal%20Ops%20Assistant%20RAG.drawio). Open it in [app.diagrams.net](https://app.diagrams.net), or open the `.drawio.html` export in a browser. **Decision record:** [ADR-003](../adr/ADR-003-no-llm-tool-access-deterministic-tool-gateway.md)

**Scenario.** Ops and customer-care employees ask about SOPs, refund-exception rules, SLAs and escalation paths. They also look up orders and customers. Unauthorized actions and data leaks are the main risks.

**Constraints:** internal only (VPN + SSO); all data in-country (PDPL).

**Assumptions:**
- 3,000 documents ≈ 60k pages ≈ **120k chunks**.
- About 1% of chunks change per day.
- 300 employees ask about 6,000 questions a day.

## The two paths (see diagram)

- **Path A, offline ingestion:** sources (wiki pages, policy PDF/Word files, scanned Arabic circulars through OCR) → object storage → chunking & metadata tagging → embedding service → Vector DB (Qdrant). It is started by an admin upload, a wiki webhook or the nightly sync.
- **Path B, online inference:** internal web app → backend service → RAG service. Inside the RAG service:
  1. Query parsing & intent gate
  2. Input safeguard
  3. Query embedding
  4. Qdrant top-K, then reranking
  5. LLM generation (with guardrails)
  6. Output safeguard
  7. Response
- **What the paths share:** only the Vector DB. Path A writes it and Path B only reads it.

## Three trade-off decisions

**1. Parsing, chunking and sync**

- **Chunking.** Options: a fixed 500-character window, or heading/paragraph-aware chunks.
  - **Choice:** heading/paragraph chunks of 300–500 tokens with 15% overlap. Each chunk carries its section path ("Refunds › §3.2 Exceptions"). FAQ pages get one Q&A per chunk.
  - **Why:** SOPs are already split into numbered sections, and fixed windows cut rules mid-sentence.
  - **Not chosen:** semantic chunking costs an extra model pass per document for little gain on structured text. Revisit it for messy pages.
- **IDs and updates.** `doc_id` is the source system's ID, plus a `version_hash` and `chunk_id = doc_id:section:n`. Each chunk also carries `access_level`, `dept`, `lang`, `effective_date` and `embed_model`.
  - **Update:** upsert the new chunks first, then delete the old ones by `doc_id` and old hash. There's never a moment with no answer.
  - **Delete:** delete by a `doc_id` filter.
  - **Nightly reconciliation:** compare source IDs with indexed IDs and delete any orphans.
- **Hard formats.** Options: Tesseract (free, but weak on stamped Arabic scans and tables) vs a commercial OCR API in an in-country region.
  - **Choice:** ask policy owners for the digital originals first. OCR only what's left, using the in-country API. Pages with confidence below 0.85 go to human review and aren't indexed until checked.
  - **No crawler:** we own every source, so webhooks plus a nightly sync beat a crawl schedule.

**2. Embedding compute and retrieval**

- **Throughput.** The session's rates are about 6 chunks/s on CPU and about 60/s on GPU. For the first 120k-chunk backfill:

  | Setup | Backfill time |
  |---|---|
  | 1 CPU worker | ≈ 5.5 h |
  | 8 CPU workers | ≈ 45 min |
  | 1 GPU | ≈ 35 min |

  The daily change (about 1,200 chunks) takes about 4 min on one CPU.
  - **Choice:** a job queue with CPU workers that autoscale from 1 to 8. A GPU would sit idle more than 99% of the time.
- **Model consistency.** The embedding model's name and version are pinned in the collection metadata and on every point. The query embedder refuses to run if they don't match.
  - **Changing the model:** build `ops_kb_v2` in the background, evaluate it, then point the `ops_kb` alias at it. Rollback is instant.
- **Top-K.** Options:
  - K = 5 with no reranker: cheap, but misses answers that rank 6th to 11th.
  - K = 50 sent straight to the LLM: the answer gets buried, and it costs about 10× the tokens.
  - **Choice:** K = 20, then a multilingual cross-encoder reranks them down to the top 5.
  - **Access control inside the search:** the search filters on `access_level ≤ user role`, so a chunk the employee may not see never reaches the LLM.
  - **Tuning:** K, the top-N and the score threshold are config values, tuned on a 100-question evaluation set (recall@K, answer correctness).
  - **Fallback:** if the best reranker score is below the threshold, the service replies "I don't know" without calling the LLM.

**3. Cost control and the AI harness**

- **Short-circuit.** Options: an LLM router (adds about 0.5 s and tokens to every message) or rules plus a small classifier (about 10 ms on CPU).
  - **Choice:** the classifier.
  - **Effect:** small talk and off-topic questions get fixed replies before the safeguard, embedding, Vector DB or LLM run. Action requests are refused, with a link to the ticket workflow. If about 25% of messages are greetings and thanks (to be checked in the logs), that share of LLM cost disappears.
- **Guardrails.** Options: rules only in the system prompt, or a two-way safeguard.
  - **Why not prompt-only:** the rules live inside the model being attacked. The session's example: Llama follows "delete this data".
  - **Choice:** one guard model (safeguard family, self-hosted in-country) runs twice:
    - **On the question:** prompt injection, jailbreak, PII.
    - **On the answer:** PII/PDPL masking, grounding (the answer must cite a retrieved chunk), tone.
  - **Backstops:** deterministic regex catches national IDs, IBANs, card numbers and phone numbers. The system-prompt rules stay as a second layer.
- **Tool breaches.** The LLM has **no tools**.
  - **Who calls tools:** the intent gate chooses the tool, and the Tool Gateway runs it.
  - **What the gateway can run:** a read-only allow-list, with the **employee's own token**, so the Order API applies its usual region-based permissions.
  - **On every call:** PII is masked and the call is audited.
  - **Data, not instructions:** chunks and tool output reach the LLM marked as data. New documents are also scanned for injection text at ingestion. See ADR-003.
- **Latency budget (P95, document path)** ≈ **2.9 s**, inside the 4 s target:

  | Step | ms |
  |---|---|
  | Backend + auth | 30 |
  | Intent gate | 10 |
  | Input safeguard | 400 |
  | Query embedding | 30 |
  | Qdrant search | 20 |
  | Rerank 20 | 150 |
  | LLM, about 200 tokens | 1,800 |
  | Output safeguard | 400 |
  | Return | 30 |

## Feasibility and over-engineering check

- **MVP shape:** one deployable modular monolith (`api`, `ingestion`, `rag`, `tool-adapter` and `harness-config` modules) plus Qdrant and object storage.
  - **No sharding:** one Qdrant node is enough, since 120k × 1024-dim vectors ≈ 0.5 GB fits in memory. Snapshots handle backup.
  - **Extract first: the ingestion and embedding workers.** OCR and re-embedding are bursty and need lots of CPU and RAM, while the API is light and latency-sensitive.
  - **Extract next:** guard-model serving, if it needs a GPU.
- **Not needed yet:** hybrid search, GraphRAG, a semantic cache, a GPU pool, a web crawler, separate microservices.
- **Pushback.** A stakeholder asks: *"Let the assistant issue refunds and cancel orders by itself."*
  - **Why not:** a single prompt injection or misread intent becomes money out of the company, with no human check.
  - **Alternative:** tools stay read-only. For an action, the assistant **drafts a ticket** in the existing refund workflow (order ID filled in, policy section cited), and a human approves it.
  - **Later:** a scoped write tool with explicit confirmation and per-role limits, e.g. up to 200 SAR.

## Bonus: Admin Guardrail Config

```yaml
version: 3
tone: {style: professional, language: match_user, max_words: 150}        # ar | en
grounding:
  answer_only_from: [retrieved_chunks, tool_results]
  require_citation: true                                                  # doc title + section
  min_rerank_score: 0.35
  fallback: "I don't know this one. Please contact {policy_owner}."
forbidden_topics: [other_employees_salaries, legal_advice, politics, competitor_pricing, credentials]
tools:
  allow: [get_order_status, get_customer_summary]                         # read-only
  deny: ["*refund*", "*cancel*", "*delete*", "*update*"]
  run_as: end_user_token
  max_calls_per_turn: 2
pii:
  block_in_query: [card_number]
  mask_in_answer: [phone, email, national_id, iban, card_number]
```
