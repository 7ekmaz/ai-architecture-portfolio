"""Query Rewriter: turns a message plus the conversation into standalone work items.

The chat history itself is never embedded. Only the standalone question built here goes to search.
"""
import re

from .intent_gate import ENTITIES
from .settings import load_prompt
from .text import normalise

TOOLS = {"order_id": "get_order_status", "invoice_id": "get_invoice", "customer_id": "get_customer_summary"}


class QueryRewriter:
    def __init__(self, llm_gateway):
        self.llm_gateway = llm_gateway
        self.prompt = load_prompt("rewrite.v1")

    def plan(self, question, intent, context):
        entities, resolved = dict(intent["entities"]), []
        kind = intent["kind"]

        # "Is it late?" -> take the order number from the conversation's slots.
        if intent["refers_back"] and not entities and context["slots"].get("last_entity"):
            name = context["slots"]["last_entity"]
            entities[name] = context["slots"][name]
            resolved.append(f'"it" means {name.replace("_id", "")} {entities[name]}')
            if kind == "policy":
                kind = "policy_and_lookup"

        lookups = [{"tool": TOOLS[name], "arguments": {name: value}} for name, value in entities.items()]
        if kind in ("lookup", "action_request") and not lookups:
            return {"kind": kind, "clarify": "Which order, invoice or customer do you mean? Please give me the number.",
                    "lookups": [], "policy_question": None, "resolved": resolved}

        policy_question = None
        if kind in ("policy", "policy_and_lookup"):
            policy_question = self._without_ids(question)
            previous = context["slots"].get("last_policy_question")
            if intent["follow_up"] and previous:
                policy_question = self._standalone(question, previous, context)
                resolved.append(f"follow-up of: {previous}")
        return {"kind": kind, "clarify": None, "lookups": lookups if kind != "policy" else [],
                "policy_question": policy_question, "resolved": resolved}

    def _standalone(self, question, previous, context):
        prompt = {"system": self.prompt, "user": f"EARLIER QUESTION: {previous}\nLAST MESSAGE: {question}", "max_tokens": 300}
        result = self.llm_gateway.complete("rewrite", prompt)
        # The offline provider returns nothing here, so the rule is: earlier question + new words.
        return result.text or f"{previous} {question}"

    @staticmethod
    def _without_ids(question):
        text = normalise(question)
        for pattern in ENTITIES.values():
            text = pattern.sub(" ", text)
        return re.sub(r"\s+", " ", text).strip()
