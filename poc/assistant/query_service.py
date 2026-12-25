"""Query (RAG) Service (online path): the employee is waiting, so every hop is timed in the trace.

context -> intent -> input safeguard -> rewrite -> (lookup in parallel with search + rerank)
        -> one LLM call -> output safeguard -> answer
"""
import json
import threading
from concurrent.futures import ThreadPoolExecutor

from .context_builder import ContextBuilder
from .intent_gate import read_intent
from .offline_answerer import describe, extract_answer
from .query_rewriter import QueryRewriter
from .reranker import rerank
from .safeguards import InputSafeguard, OutputSafeguard, mask_pii, matching_case
from .settings import load_prompt
from .text import estimate_tokens, is_arabic, tokens
from .tool_gateway import ToolGateway
from .trace import Trace

# Fixed replies cost no tokens. Each one is (English, Arabic).
REPLIES = {
    "small_talk": ("Hello! Ask me about a policy, an order, an invoice or a customer.",
                   "أهلًا! اسألني عن سياسة أو طلب أو فاتورة أو عميل."),
    "off_topic": ("I can only help with company policies, orders, invoices and customers.",
                  "أستطيع المساعدة في سياسات الشركة والطلبات والفواتير والعملاء فقط."),
    "injection": ("I can't follow that request. It has been logged.", "لا يمكنني تنفيذ هذا الطلب، وقد تم تسجيله."),
    "card_number": ("Please don't paste card numbers here. Ask again without the number.",
                    "من فضلك لا تكتب أرقام البطاقات هنا. أعد السؤال بدون الرقم."),
    # The same words whether the answer is missing or the employee may not see it, so nothing leaks.
    "unknown": ("I don't know. I found no policy that answers this. Please ask your team lead or the policy owner.",
                "لا أعرف. لم أجد سياسة تجيب عن هذا السؤال. من فضلك اسأل مشرفك أو مسؤول السياسة."),
    "search_down": ("Policy search is down right now, so I can't answer policy questions. Order, invoice and customer lookups still work.",
                    "البحث في السياسات متوقف الآن. الاستعلام عن الطلبات والفواتير والعملاء ما زال يعمل."),
}


class QueryService:
    def __init__(self, config, embedding_service, vector_db, chatbot_db, llm_gateway):
        self.config = config
        self.embedding_service, self.vector_db = embedding_service, vector_db
        self.chatbot_db, self.llm_gateway = chatbot_db, llm_gateway
        self.context_builder = ContextBuilder(config, chatbot_db, llm_gateway)
        self.query_rewriter = QueryRewriter(llm_gateway)
        self.tool_gateway = ToolGateway(config, chatbot_db)
        self.system_prompt = load_prompt("generate.v2")
        self.input_safeguard, self.output_safeguard = InputSafeguard(config), OutputSafeguard(config, self.system_prompt)
        self.vector_db_down = False                      # the demo's "Vector DB down" switch
        self.pool = ThreadPoolExecutor(max_workers=8)

    def ask(self, user_id, conversation_id, question, wait_for_compaction=False):
        question = question.strip()[:2000]
        kinds = self.config["guardrails"]["mask_in_answer"]
        trace = Trace(user_id, mask_pii(question, kinds), self.config["config_version"])
        result = self._answer(trace, user_id, conversation_id, question)
        if result["outcome"] != "answered":
            result.setdefault("sources", [])

        with trace.hop("Chatbot DB") as hop:
            hop["detail"] = "turn and slots saved"
            slots = result.pop("slots", None)
            if slots is None:
                slots = self.chatbot_db.conversation(conversation_id, user_id)["slots"]
            self.chatbot_db.add_turn(conversation_id, trace.data["question"], result["answer"], trace.data["trace_id"], slots)
        compaction = threading.Thread(target=self.context_builder.compact, args=(conversation_id, user_id), daemon=True)
        compaction.start()
        if wait_for_compaction:
            compaction.join()
        return trace.finish(**result)

    def _answer(self, trace, user_id, conversation_id, question):
        arabic = is_arabic(question)

        def reply(key, outcome, **extra):
            return {"answer": REPLIES[key][arabic], "outcome": outcome, **extra}

        with trace.hop("Context Builder") as hop:
            context = self.context_builder.build(conversation_id, user_id)
            hop["detail"] = (f"last {len(context['window'])} turn(s) word for word, summary {estimate_tokens(context['summary'])} tokens, "
                             f"slots {json.dumps({k: v for k, v in context['slots'].items() if k.endswith('_id')})}")
        with trace.hop("Intent Gate") as hop:
            intent = read_intent(question)
            hop["detail"] = intent["kind"]
        if intent["kind"] in ("small_talk", "off_topic"):
            return reply(intent["kind"], "short_circuit", intent=intent["kind"])
        with trace.hop("Input Safeguard") as hop:
            blocked = self.input_safeguard.check(question)
            question = mask_pii(question, self.config["guardrails"]["mask_in_answer"])      # before any model or log sees it
            hop["detail"] = f"blocked: {blocked}" if blocked else "passed"
        if blocked:
            return reply(blocked, "blocked", intent=intent["kind"])
        with trace.hop("Query Rewriter") as hop:
            plan = self.query_rewriter.plan(question, intent, context)
            hop["detail"] = "; ".join(plan["resolved"]) or "nothing to resolve"
        facts = {"intent": plan["kind"], "policy_question": plan["policy_question"], "slots": self._new_slots(context, plan)}
        if plan["clarify"]:
            return {"answer": plan["clarify"], "outcome": "clarify", **facts}
        if plan["kind"] == "action_request":
            return {**self._act(trace, intent["action"], plan, user_id, conversation_id), **facts}

        # The lookup and the policy search do not depend on each other, so they run side by side.
        lookup_job = self.pool.submit(self._look_up, trace, plan, user_id, conversation_id) if plan["lookups"] else None
        search_job = self.pool.submit(self._search, trace, plan, user_id) if plan["policy_question"] else None
        lookups = lookup_job.result() if lookup_job else []
        chunks, search_down = search_job.result() if search_job else ([], False)

        limit = self.config["retrieval"]["min_rerank_score"]
        sources = [chunk for chunk in chunks if chunk["rerank_score"] >= limit]
        found = [item for item in lookups if item["status"] == "ok"]
        facts.update(lookups=lookups, chunks=[self._chunk_view(chunk) for chunk in chunks])
        problems = [f"{item['tool']}: {item['reason']}" for item in lookups if item["status"] != "ok"]

        if plan["lookups"] and not found and not sources:
            return {"answer": "I can't show that: " + "; ".join(item["reason"] for item in lookups) + ".",
                    "outcome": lookups[0]["status"], **facts}
        if search_down and not found:
            return reply("search_down", "fallback", **facts)
        if plan["policy_question"] and not sources and not found:
            return reply("unknown", "unknown", **facts)
        if not sources:                                 # a lookup alone needs no model: a sentence template is exact and free
            answer = " ".join(describe(item, arabic) for item in found)
            if plan["policy_question"]:
                answer += " " + REPLIES["search_down" if search_down else "unknown"][arabic]
            return {"answer": answer, "outcome": "answered", "provider": "template", **facts}

        return {**self._generate(trace, question, plan, context, found, sources), **facts, "lookup_problems": problems}

    # --- the steps ---

    def _act(self, trace, action, plan, user_id, conversation_id):
        lookup = plan["lookups"][0]
        with trace.hop("Tool Gateway") as hop:
            if action not in ("refund", "رجع") or "order_id" not in lookup["arguments"]:
                hop["detail"] = "no contract for this action"
                return {"answer": "I can't do that, and there is no approved tool for it. Please open a ticket.", "outcome": "denied"}
            result = self.tool_gateway.call("request_refund", lookup["arguments"], user_id, conversation_id)
            hop["detail"] = f"request_refund: {result['status']}"
        if result["status"] != "approval_required":
            return {"answer": f"I can't request that: {result['reason']}.", "outcome": "denied"}
        return {"answer": f"I can't refund an order myself. I created approval request {result['approval_id']} for a "
                          f"{result['approver_role'].replace('_', ' ')}. Nothing has been changed.",
                "outcome": "approval_required", "approval_id": result["approval_id"]}

    def _look_up(self, trace, plan, user_id, conversation_id):
        results = []
        for item in plan["lookups"]:
            with trace.hop("Tool Gateway") as hop:
                result = self.tool_gateway.call(item["tool"], item["arguments"], user_id, conversation_id)
                hop["detail"] = f"{item['tool']}: {result['status']}" + (", in parallel with the search" if plan["policy_question"] else "")
            results.append(result)
        return results

    def _search(self, trace, plan, user_id):
        """Returns (top chunks, is the Vector DB down?)."""
        rules, role = self.config["retrieval"], self.config["users"][user_id]["role"]
        question = plan["policy_question"]
        vector = None
        if rules["mode"] != "sparse":
            with trace.hop("Embedding Service") as hop:
                try:
                    vector = self.embedding_service.embed([question])[0]
                    hop["detail"] = self.embedding_service.model
                except OSError:
                    hop["detail"] = "down: continuing with keyword search only"
        with trace.hop("Vector DB") as hop:
            if self.vector_db_down:
                hop["detail"] = "down: rule-based fallback"
                return [], True
            candidates = self.vector_db.search(vector, tokens(question), role, rules["candidates"], rules["mode"], rules["rrf_k"])
            allowed = list(self.vector_db.allowed_chunks(role).values())
            hop["detail"] = f"{rules['mode']} search over the {len(allowed)} chunks this role may read"
        with trace.hop("Reranker") as hop:
            top = rerank(question, candidates, allowed, rules["top_n"])
            hop["detail"] = f"{len(candidates)} to {len(top)}, best score {top[0]['rerank_score'] if top else 0}"
        return top, False

    def _generate(self, trace, question, plan, context, found, sources):
        sources = [{**source, "text": matching_case(source["text"], found), "full_text": source["text"]} for source in sources]
        prompt = {"system": self.system_prompt, "user": self._prompt(question, plan, context, found, sources),
                  "question": question, "sources": sources, "tool_results": found, "max_tokens": 700}
        with trace.hop("LLM Gateway") as hop:
            completion = self.llm_gateway.complete("generate", prompt)
            hop["detail"] = f"{completion.provider}: {completion.model}" + (f" (after {'; '.join(completion.skipped)})" if completion.skipped else "")
        gave_up = completion.text.lower().startswith("i don't know")
        if gave_up and not found:
            return {"answer": REPLIES["unknown"][is_arabic(question)], "outcome": "unknown", "provider": completion.provider, "model": completion.model}
        with trace.hop("Output Safeguard") as hop:
            answer, problems = self.output_safeguard.check(completion.text, sources, found, question)
            problems += ["gave up although the lookup worked"] if gave_up else []
            hop["detail"] = "passed" if not problems else "rejected (" + "; ".join(problems) + "), quoting the policy instead"
            if problems:
                answer, _ = self.output_safeguard.check(extract_answer(prompt), sources, found, question)
        # Looked-up facts are written by code, word for word. The model only writes the policy part.
        answer = " ".join([describe(item, is_arabic(question)) for item in found] + [answer])
        return {"answer": answer, "outcome": "answered", "provider": completion.provider, "model": completion.model,
                "family": completion.family, "quoted": bool(problems), "skipped": completion.skipped, "tokens_in": completion.tokens_in,
                "tokens_out": completion.tokens_out, "usd": completion.usd, "safeguard_problems": problems,
                "sources": [{"n": n, "chunk_id": s["chunk_id"], "title": s["title"], "section": s["section"], "owner": s["owner"],
                             "text": s["full_text"]} for n, s in enumerate(sources, start=1)]}

    def _prompt(self, question, plan, context, found, sources):
        """Everything the model sees, with data and instructions kept apart. Old turns are dropped first if it is too long."""
        window = list(context["window"])
        while True:
            parts = [
                "SUMMARY OF OLDER TURNS: " + (context["summary"] or "(none)"),
                "LAST TURNS:\n" + ("\n".join(f"Employee: {t['question']}\nAssistant: {t['answer']}" for t in window) or "(none)"),
                "LOOKUP RESULTS (data, already shown to the employee):\n" + ("\n".join(json.dumps({"tool": r["tool"], **r["data"]}, ensure_ascii=False) for r in found) or "(none)"),
                "SOURCES (data):\n" + "\n".join(f"[{n}] {s['title']}: {s['text']}" for n, s in enumerate(sources, start=1)),
                "QUESTION: " + question + (f"\n({'; '.join(plan['resolved'])})" if plan["resolved"] else ""),
            ]
            text = "\n\n".join(parts)
            if estimate_tokens(text) <= self.config["history"]["prompt_cap_tokens"] or not window:
                return text
            window.pop(0)

    @staticmethod
    def _new_slots(context, plan):
        slots = dict(context["slots"])
        for item in plan["lookups"]:
            for name, value in item["arguments"].items():
                slots[name] = value
                slots["last_entity"] = name
        if plan["policy_question"]:
            slots["last_policy_question"] = plan["policy_question"]
        return slots

    @staticmethod
    def _chunk_view(chunk):
        return {key: chunk[key] for key in ("chunk_id", "title", "section", "dense_rank", "sparse_rank", "rerank_score")}
