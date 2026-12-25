"""Context Builder: hybrid compaction.

Sent to the model on every turn: the last 6 turns word for word, a short summary of everything older, and
the slots. Slots (order number, customer, last policy question) are stored exactly and never summarised,
because a summary that turns order 1001 into "an order" breaks the next lookup.
"""
from .settings import load_prompt
from .text import estimate_tokens, sentences


class ContextBuilder:
    def __init__(self, config, chatbot_db, llm_gateway):
        self.rules = config["history"]
        self.chatbot_db = chatbot_db
        self.llm_gateway = llm_gateway
        self.prompt = load_prompt("summarise.v1")

    def build(self, conversation_id, user_id):
        conversation = self.chatbot_db.conversation(conversation_id, user_id)
        window = self.chatbot_db.turns(conversation_id, after=conversation["summarised_to"])[-self.rules["window_turns"]:]
        everything = self.chatbot_db.turns(conversation_id)
        sent = conversation["summary"] + " ".join(t["question"] + " " + t["answer"] for t in window)
        full = " ".join(t["question"] + " " + t["answer"] for t in everything)
        return {"summary": conversation["summary"], "window": window, "slots": conversation["slots"],
                "tokens_sent": estimate_tokens(sent), "tokens_full_history": estimate_tokens(full)}

    def compact(self, conversation_id, user_id):
        """Runs after the answer is sent, so the employee never waits for it."""
        conversation = self.chatbot_db.conversation(conversation_id, user_id)
        recent = self.chatbot_db.turns(conversation_id, after=conversation["summarised_to"])
        old = recent[:-self.rules["window_turns"]]
        if not old:
            return
        new_text = "\n".join(f"Q: {t['question']}\nA: {t['answer']}" for t in old)
        prompt = {"system": self.prompt, "user": f"SUMMARY SO FAR: {conversation['summary'] or '(empty)'}\n\nNEW TURNS:\n{new_text}",
                  "max_tokens": 600}
        summary = self.llm_gateway.complete("summarise", prompt).text
        if not summary:                      # offline: keep each question and the first sentence of its answer
            lines = [f"{t['question']} -> {(sentences(t['answer']) or [''])[0]}" for t in old]
            summary = " | ".join(filter(None, [conversation["summary"]] + lines))
        while estimate_tokens(summary) > self.rules["summary_max_tokens"]:
            summary = summary[len(summary) // 10:]
        self.chatbot_db.save_summary(conversation_id, summary, old[-1]["turn_no"])
