# ADR-008: Every write waits for a person, and the wait is a database row

- **Status:** Accepted
- **Date:** 2026-12-25
- **Use case:** Internal Operations Assistant, prepared for the Round 2 agent layer
- **Diagram:** [Agentic Extension Hooks](../diagrams/capstone-agentic-hooks.drawio)

## Context

Round 2 adds an agent that can plan several steps and will want to change things, such as refunding an order. ADR-003 keeps tools away from the model today. We need a way to let writes in later without redesigning the services, and without trusting a model with money.

- An approval can take minutes or a whole day. A service can restart many times in between.
- The same request can arrive twice: a double click, a retry, or an agent that repeats itself.
- The person who asks must never be the person who approves.

## Options

| | **A. The assistant asks "Are you sure?" in the chat** | **B. A row in `approvals`, decided by another person** | **C. A workflow engine (such as Temporal)** |
|---|---|---|---|
| Who approves | The person who asked | Someone with the approver role | Someone with the approver role |
| Survives a restart | No | Yes | Yes |
| Asked twice | Pays twice | Same key, same row, one payment | Handled by the engine |
| New parts to run | None | None, we already run PostgreSQL | A cluster to operate |

**The best case for C** is that it handles timers, retries and long workflows well. For one kind of write a day, it is a system to run and learn with nothing yet to carry.

## Decision

**Option B.** The Tool Gateway never runs a write directly. It stores a row with:

- the tool and its exact arguments,
- who asked, and which role must approve,
- an **idempotency key**: a fingerprint of tool + arguments, unique in the table,
- `resume_state`: what is needed to continue after the decision.

The states are `PENDING → APPROVED → EXECUTED`, or `REJECTED` / `EXPIRED` after 24 hours. Day 1 stops at `APPROVED`: `execution_enabled` is `false` in the tool contract.

## Consequences

- **Positive:** no process sleeps while it waits. A restart loses nothing. Asking twice creates one request. The agent of Round 2 uses the same gateway, so it gets the same limits.
- **Negative:** refunds stay slower than a direct button. Approvers may click through without reading, so the request must show the policy it relies on, and we track how fast approvals happen.
- **How we check it:** test case G10, and an automated rule that fails the build if any write tool lacks human approval ([check_architecture.py](../poc/evals/check_architecture.py)).
- **Revisit when** there are more than 3 write tools, or one task needs more than one approval. Then compare with a workflow engine again.
