"""Tool Gateway: the only code that can reach the Business APIs.

The LLM never calls a tool. The Query (RAG) Service asks this gateway, and the gateway checks the contract
(contracts/tools.json) every time: known tool, valid arguments, allowed role, allowed region. In Round 2 the
Agent Orchestrator calls the same method, so an agent can never do more than the contract allows.
"""
import hashlib
import json
import re

from .settings import ROOT

SOURCES = {"get_order_status": ("orders", "order_id"), "get_invoice": ("invoices", "invoice_id"),
           "get_customer_summary": ("customers", "customer_id"), "request_refund": ("orders", "order_id")}


class ToolGateway:
    def __init__(self, config, chatbot_db):
        self.users = config["users"]
        self.chatbot_db = chatbot_db
        contracts = json.loads((ROOT / "contracts" / "tools.json").read_text(encoding="utf-8"))
        self.tools = {tool["name"]: tool for tool in contracts["tools"]}
        self.business_api = json.loads((ROOT / "data" / "business_api.json").read_text(encoding="utf-8"))

    def call(self, tool_name, arguments, user_id, conversation_id):
        result = self._checked_call(tool_name, arguments, user_id, conversation_id)
        self.chatbot_db.audit(user_id, tool_name, arguments, result["status"])
        return {"tool": tool_name, "arguments": arguments, **result}

    def _checked_call(self, tool_name, arguments, user_id, conversation_id):
        tool = self.tools.get(tool_name)
        if not tool:
            return {"status": "denied", "reason": "no such tool"}
        if not self._valid(arguments, tool["inputSchema"]):
            return {"status": "denied", "reason": "arguments do not match the contract"}
        policy, user = tool["_meta"]["policy"], self.users[user_id]
        if user["role"] not in policy["roles"]:
            return {"status": "denied", "reason": f"your role ({user['role'].replace('_', ' ')}) may not use {tool_name}"}

        table, key = SOURCES[tool_name]
        record = self.business_api[table].get(arguments[key])
        if not record:
            return {"status": "not_found", "reason": f"{arguments[key]} does not exist"}
        if policy["region_scoped"] and user["region"] not in ("*", record["region"]):
            return {"status": "denied", "reason": "this record belongs to another region"}

        if not tool["annotations"]["readOnlyHint"]:
            return self._ask_a_human(tool_name, arguments, user_id, conversation_id, policy)
        data = {field: record[field] for field in policy["return_fields"]}
        if "compare" in policy:
            data.update(self._compare(data, policy["compare"]))
        return {"status": "ok", "data": data}

    @staticmethod
    def _compare(data, rule):
        """Code decides which side of a policy limit a number is on. A small model once said 6 hours is "more than 24"."""
        value = data[rule["field"]]
        side = "more" if value > rule["limit"] else "less"
        return {rule["result"]: f"{side} than {rule['limit']} {rule['unit']} late" if value else "not late"}

    @staticmethod
    def _valid(arguments, schema):
        rules = schema["properties"]
        return (set(schema["required"]) <= set(arguments) <= set(rules)
                and all(isinstance(value, str) and re.match(rules[name]["pattern"], value) for name, value in arguments.items()))

    # --- Round 2 hook: a write waits for a person ---

    def _ask_a_human(self, tool_name, arguments, user_id, conversation_id, policy):
        key = hashlib.sha256(json.dumps([tool_name, arguments], sort_keys=True).encode()).hexdigest()[:16]
        approval = self.chatbot_db.request_approval(
            key, conversation_id, tool_name, arguments, user_id, policy["approver_role"],
            resume_state={"next_step": tool_name, "arguments": arguments, "conversation_id": conversation_id})
        return {"status": "approval_required", "approval_id": approval["approval_id"], "approver_role": policy["approver_role"]}

    def decide(self, approval_id, approve, user_id):
        approval = next((a for a in self.chatbot_db.approvals() if a["approval_id"] == approval_id), None)
        if not approval or approval["status"] != "PENDING":
            return "This request is not waiting for a decision."
        if self.users[user_id]["role"] != approval["approver_role"]:
            return f"Only a {approval['approver_role'].replace('_', ' ')} can decide this."
        if user_id == approval["requested_by"]:
            return "You cannot approve your own request."
        self.chatbot_db.decide(approval_id, "APPROVED" if approve else "REJECTED", user_id)
        self.chatbot_db.audit(user_id, f"decide:{approval['tool']}", {"approval_id": approval_id}, "approved" if approve else "rejected")
        if not approve:
            return "Rejected. Nothing was changed."
        if not self.tools[approval["tool"]]["_meta"]["policy"].get("execution_enabled"):
            return "Approved and recorded. Execution is switched off until Round 2, so nothing was changed."
        raise NotImplementedError("Round 2: the Agent Orchestrator resumes from approval['resume_state'] here")
