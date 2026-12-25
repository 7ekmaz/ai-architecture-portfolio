# Internal Operations Assistant: runnable PoC

A small, working slice of the [capstone design](../capstone/architecture-document.pdf). Employees ask about policies and look up orders, invoices and customers. It needs **Python 3.9 or newer and nothing else**: no packages, no database, no API key.

**Demo video:** [English (3:59)](demo/demo-video.mp4) · [script](demo/demo-script.md) · [Arabic with English captions (3:55)](demo/demo-video-ar.mp4) · [script](demo/demo-script-ar.md)

```bash
python poc/run.py                     # then open http://127.0.0.1:8000
python poc/evals/run_evals.py         # 10 test cases + the release gate
python poc/evals/failover_drill.py    # stops the primary model and measures what happens
python poc/evals/weekly_review.py     # monitoring, drift, and bad answers turned into draft tests
python poc/evals/check_architecture.py  # architecture rules as automated tests
```

The page has three tabs. **Assistant** answers and shows every step it took. **Release gate** runs the test cases and can try a bad setting. **Monitoring** compares live numbers with their targets.

All data is fake. Free model plans run outside the Kingdom, so never put real customer data in this demo.

## Who does what: the model or the code?

The model only words the policy part of an answer. Code does everything that must be exact:

| Step | Done by |
|---|---|
| Route, access filter, "I don't know" limit | Code |
| Comparing a number with a policy limit (6 hours is *less than* 24) | Tool Gateway |
| The looked-up facts in the answer | A template |
| Which source a sentence came from | Output Safeguard |
| Wording the policy part | The model, then checked |

This split comes from a real failure: a small model called an order that was 6 hours late "more than 24 hours late" and offered the wrong refund. That case is now test G05.

## Which model answers?

The LLM Gateway tries these in order, and moves on inside the same request when one fails:

| Order | Provider | Writes answers | What you need |
|---|---|---|---|
| 1 | Groq | GPT-OSS 120B | A free key: copy `poc/.env.example` to `poc/.env` and paste it |
| 2 | Ollama, on your computer | Llama 3.2 3B | `ollama pull llama3.2:3b`, and Ollama running |
| 3 | Offline | Quotes the policy text | Nothing |

## What each file stands for

File names match the component names in the [C2](../diagrams/capstone-c2-service-deployment.png) and [C3](../diagrams/capstone-c3-dual-path.png) diagrams.

| File in `assistant/` | Component | In the target design |
|---|---|---|
| `ingestion_service.py` | Ingestion Service | Same steps, plus OCR, run by Airflow |
| `embedding_service.py` | Embedding Service | BGE-M3, pinned (here: a small hashing stand-in) |
| `vector_db.py` | Vector DB | Qdrant (here: SQLite, same access filter and rank fusion) |
| `query_service.py` and its helpers | Query (RAG) Service | Same order of steps |
| `reranker.py` | Reranker | A multilingual cross-encoder (here: weighted word overlap) |
| `safeguards.py` | Input and Output Safeguard | These rules plus a guard model on our own GPU |
| `tool_gateway.py` | Tool Gateway | Same contracts, real Business APIs |
| `llm_gateway.py` | LLM Gateway | Groq (KSA region), then Qwen3-32B on our own GPU |
| `chatbot_db.py` | Chatbot DB | PostgreSQL, same tables |

## The 10 test cases

`evals/golden_set.jsonl` covers: an English and an Arabic policy question, an exact error code, a lookup plus a policy in one question, a follow-up that needs an earlier order number, a question no policy covers, a document and a lookup the role may not see, a prompt injection, and a refund that must wait for a person.

The gate checks each stage separately and exits with an error when a score is too low. See it block a bad setting:

```bash
python poc/evals/run_evals.py --set retrieval.min_rerank_score=0
```

With real models, add `--live`. Add `--judge` to score faithfulness with a model from another family than the writer. The judge must first agree with at least 9 of 10 hand-labelled claims in `evals/judge_calibration.jsonl`, or its score does not count.

**Measured on 25 December 2026** (one laptop, GTX 1660 Ti; writer Llama 3.2 3B, judge Qwen3 8B): 10 of 10 cases pass, judge agreement 0.90, faithfulness 1.00 (8 of 8 claims), median answer 0.8 s. These are small numbers from a small set. They show that the checks work, not how good the production model will be.

The same checks run on every push: [release-gate.yml](../.github/workflows/release-gate.yml).

## Hooks for Round 2 (agents)

- **Tools:** `contracts/tools.json` uses the Model Context Protocol shape (`inputSchema`, `annotations`) and adds our access rules.
- **Approval:** `request_refund` never runs. It creates a row in `approvals` with everything an agent needs to continue after a person decides.
- **Models:** callers ask the LLM Gateway for a role, so an agent's `plan` role is one new entry in `config.json`.
