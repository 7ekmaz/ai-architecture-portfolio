# ADR-003: The LLM gets no tools; a deterministic Tool Gateway runs lookups

- **Status:** Accepted
- **Date:** 2026-12-02
- **Use case:** Internal Operations Assistant (RAG + tools)
- **Diagram:** [Internal Ops Assistant RAG](../diagrams/Internal%20Ops%20Assistant%20RAG.drawio)

## Context

Employees ask policy questions, and they also ask about specific orders and customers ("why is order 123 late?").

- **Data:** the Order / Customer API returns personal data (PDPL).
- **Risks:** unauthorized actions and data leaks.
- **Inputs:** both the question and the retrieved documents can carry prompt-injection text.

## Options

| | **A. LLM function calling** | **B. Deterministic Tool Gateway (LLM holds no tools)** |
|---|---|---|
| How | The LLM sees the tool schemas and decides which tool to call, and with which arguments. | The intent gate classifies the question and extracts the ID. The RAG service calls a read-only allow-list with the employee's token, and the LLM only phrases the masked result. |
| Injection impact | Injected text can make the model call a tool or change its arguments (tool breach). | Injected text can at worst change the wording, and the output safeguard checks that. |
| Permissions | Usually a single service credential | The employee's own token, so the source API enforces its usual permissions |
| Flexibility | Handles open-ended, multi-step requests | Only the lookups the intent gate knows |
| Latency / cost | Extra LLM round-trips per tool call | One API call, no extra LLM turn |

## Decision

**Option B.** In this scenario, safety and auditability matter more than flexibility. Two read-only lookups cover the questions employees actually ask.

## Consequences

- **Positive:**
  - A prompt injection cannot trigger an action.
  - Every tool call is deterministic, permission-checked and audited.
  - No extra LLM turns.
- **Negative:**
  - New lookups need a new intent and a new gateway entry, i.e. code, not just a prompt change.
  - Multi-step questions are out of scope.
- **Revisit when** employees need multi-step tasks. Function calling would then run behind the same gateway: allow-list, user token, human confirmation for any write.
