-- Chatbot DB. SQLite in this PoC, PostgreSQL in the target design: the tables are the same.

CREATE TABLE IF NOT EXISTS conversations (
    conversation_id TEXT PRIMARY KEY,
    user_id         TEXT NOT NULL,
    summary         TEXT NOT NULL DEFAULT '',     -- rolling summary of turns older than the window
    summarised_to   INTEGER NOT NULL DEFAULT 0,   -- last turn number already inside the summary
    slots           TEXT NOT NULL DEFAULT '{}',   -- order_id, customer_id, last policy topic: never summarised
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS turns (
    conversation_id TEXT NOT NULL REFERENCES conversations (conversation_id),
    turn_no         INTEGER NOT NULL,
    question        TEXT NOT NULL,                -- stored after PII masking
    answer          TEXT NOT NULL,
    trace_id        TEXT NOT NULL,
    created_at      TEXT NOT NULL,                -- rows older than 90 days are deleted
    PRIMARY KEY (conversation_id, turn_no)
);

-- Round 2 hook: a run that waits for a person is a row, not a sleeping process.
CREATE TABLE IF NOT EXISTS approvals (
    approval_id     TEXT PRIMARY KEY,
    idempotency_key TEXT NOT NULL UNIQUE,         -- asking twice never creates two requests
    conversation_id TEXT NOT NULL,
    tool            TEXT NOT NULL,
    arguments       TEXT NOT NULL,
    requested_by    TEXT NOT NULL,
    approver_role   TEXT NOT NULL,
    status          TEXT NOT NULL,                -- PENDING, APPROVED or REJECTED
    decided_by      TEXT,
    resume_state    TEXT NOT NULL,                -- what the Agent Orchestrator needs to continue
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    created_at      TEXT NOT NULL,
    user_id         TEXT NOT NULL,
    tool            TEXT NOT NULL,
    arguments       TEXT NOT NULL,
    result          TEXT NOT NULL                 -- ok, denied, not_found, approval_required ...
);

CREATE TABLE IF NOT EXISTS feedback (
    trace_id        TEXT PRIMARY KEY,
    rating          TEXT NOT NULL,                -- up or down
    question        TEXT NOT NULL,
    answer          TEXT NOT NULL,
    created_at      TEXT NOT NULL
);
