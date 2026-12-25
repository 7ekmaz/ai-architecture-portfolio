"""Chatbot DB: conversations, turns, slots, approvals, audit log and feedback (see contracts/chatbot_db.sql)."""
import json
import sqlite3
import threading
from datetime import datetime, timedelta

from .settings import ROOT


def now():
    return datetime.now().isoformat(timespec="seconds")


class ChatbotDB:
    def __init__(self, path):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript((ROOT / "contracts" / "chatbot_db.sql").read_text(encoding="utf-8"))

    def _run(self, sql, values=()):
        with self.lock, self.db:
            return self.db.execute(sql, values).fetchall()

    # --- history ---

    def conversation(self, conversation_id, user_id):
        self._run("INSERT OR IGNORE INTO conversations (conversation_id, user_id, created_at) VALUES (?,?,?)",
                  (conversation_id, user_id, now()))
        row = dict(self._run("SELECT * FROM conversations WHERE conversation_id = ?", (conversation_id,))[0])
        if row["user_id"] != user_id:
            raise PermissionError("This conversation belongs to another employee")
        row["slots"] = json.loads(row["slots"])
        return row

    def turns(self, conversation_id, after=0):
        return [dict(r) for r in self._run(
            "SELECT * FROM turns WHERE conversation_id = ? AND turn_no > ? ORDER BY turn_no", (conversation_id, after))]

    def add_turn(self, conversation_id, question, answer, trace_id, slots):
        with self.lock:
            number = self._run("SELECT COALESCE(MAX(turn_no), 0) + 1 FROM turns WHERE conversation_id = ?", (conversation_id,))[0][0]
            self._run("INSERT INTO turns VALUES (?,?,?,?,?,?)", (conversation_id, number, question, answer, trace_id, now()))
            self._run("UPDATE conversations SET slots = ? WHERE conversation_id = ?",
                      (json.dumps(slots, ensure_ascii=False), conversation_id))
        return number

    def save_summary(self, conversation_id, summary, summarised_to):
        self._run("UPDATE conversations SET summary = ?, summarised_to = ? WHERE conversation_id = ?",
                  (summary, summarised_to, conversation_id))

    def delete_old_turns(self, days=90):
        limit = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
        self._run("DELETE FROM turns WHERE created_at < ?", (limit,))

    # --- approvals (Round 2 hook) ---

    def request_approval(self, key, conversation_id, tool, arguments, user_id, approver_role, resume_state):
        with self.lock:
            existing = self._run("SELECT * FROM approvals WHERE idempotency_key = ?", (key,))
            if existing:
                return dict(existing[0])
            number = self._run("SELECT COUNT(*) + 1 FROM approvals")[0][0]
            self._run("INSERT INTO approvals VALUES (?,?,?,?,?,?,?,'PENDING',NULL,?,?)",
                      (f"A-{number:04d}", key, conversation_id, tool, json.dumps(arguments), user_id, approver_role,
                       json.dumps(resume_state), now()))
            return dict(self._run("SELECT * FROM approvals WHERE idempotency_key = ?", (key,))[0])

    def approvals(self):
        return [dict(r) for r in self._run("SELECT * FROM approvals ORDER BY approval_id DESC")]

    def decide(self, approval_id, status, user_id):
        self._run("UPDATE approvals SET status = ?, decided_by = ? WHERE approval_id = ? AND status = 'PENDING'",
                  (status, user_id, approval_id))

    # --- audit and feedback ---

    def audit(self, user_id, tool, arguments, result):
        self._run("INSERT INTO audit_log VALUES (?,?,?,?,?)", (now(), user_id, tool, json.dumps(arguments), result))

    def audit_rows(self):
        return [dict(r) for r in self._run("SELECT * FROM audit_log")]

    def add_feedback(self, trace_id, rating):
        turn = self._run("SELECT question, answer FROM turns WHERE trace_id = ?", (trace_id,))
        if turn:
            self._run("INSERT OR REPLACE INTO feedback VALUES (?,?,?,?,?)",
                      (trace_id, rating, turn[0]["question"], turn[0]["answer"], now()))
        return bool(turn)

    def thumbs_down(self):
        return [dict(r) for r in self._run("SELECT * FROM feedback WHERE rating = 'down' ORDER BY created_at")]
