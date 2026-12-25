# ADR-007: Hybrid search from day 1, merged by rank and then reranked

- **Status:** Accepted. Replaces the "not yet: hybrid search" line in the Session 4 notes.
- **Date:** 2026-12-25
- **Use case:** Internal Operations Assistant
- **Diagram:** [C3 Dual-Path](../diagrams/capstone-c3-dual-path.drawio)

## Context

Session 4 postponed keyword search to keep the first release small. Two facts changed that:

- Employees search for exact strings: error codes (`E-417`), document numbers (`SOP-207`), form names. An embedding blurs these, so the page about the *wrong* error code can rank first.
- The vector database we already run (Qdrant) stores dense and sparse vectors in the same collection, so keyword search adds no new service.

**Constraints:** search and rerank must stay inside 205 ms of the 4 s P95. Every search must filter by `access_level`.

## Options

| | **A. Meaning search only** | **B. Hybrid: meaning + BM25, merged by RRF** | **C. A separate search engine beside the Vector DB** |
|---|---|---|---|
| Exact codes | Weak | Strong | Strong |
| Paraphrased questions | Strong | Strong | Strong |
| Parts to run | 1 | 1 | 2, with two copies of the data to keep in step |
| Access filter | One place | One place | Two places, so two chances to leak |
| Extra time | 0 ms | About 5 ms (estimate) | About 20 ms (estimate) |

**The best case for A** is that it is the simplest and our reranker already fixes the order. It still loses, because a reranker can only reorder what the search found. A code missing from the top 20 stays missing.

## Decision

**Option B.**

- Each search returns its own top list. **Reciprocal rank fusion** adds 1 ÷ (60 + rank) from each, so two score scales never have to be compared.
- 20 candidates go to the cross-encoder reranker, and 5 reach the model.
- If the best score is under 0.35, the assistant says "I don't know" and no model is called.

## Consequences

- **Positive:** exact codes are found (test case G03). One access filter covers both searches. If the Embedding Service is down, keyword search still works alone.
- **Negative:** Arabic needs its own word normalising (letter forms, prefixes), which we must maintain. The index is about 20% larger (estimate).
- **How we check it:** the release gate runs recall@5 ≥ 0.85 on every change, and one command compares the modes: `run_evals.py --set retrieval.mode=dense`.
- **What is not proven yet:** the PoC index has only 19 readable chunks, and dense, keyword and hybrid search all score 1.00 on it. The 100-question set on the full 120k chunks has to confirm the choice before release.
- **Revisit when** more than 20% of labelled failures need facts joined from several documents. Then test a knowledge graph on top of this search.
