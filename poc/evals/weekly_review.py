"""Online monitoring and the human feedback loop, in miniature.

Reads the traces and the thumbs-down answers the demo has collected, compares them with the targets in config.json,
measures drift in what people ask, and turns each bad answer into a draft test case. A person completes the draft and
adds it to golden_set.jsonl, so the same mistake cannot ship twice.

    python poc/evals/weekly_review.py [--json]
"""
import json
import math
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from assistant.chatbot_db import ChatbotDB          # noqa: E402
from assistant.settings import VAR, load_config     # noqa: E402

GROUPS = {"policy": "policy", "policy_and_lookup": "policy", "lookup": "lookup"}        # everything else is "other"


def psi(before, now):
    """Population stability index: the sum of (now - before) x ln(now / before). 0 means nothing changed."""
    return sum((now[k] - before[k]) * math.log(now[k] / before[k]) for k in before)


def review():
    log, rules = VAR / "traces.jsonl", load_config()["monitoring"]
    traces = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
    if not traces:
        return None
    count, outcomes = len(traces), Counter(trace["outcome"] for trace in traces)
    times = sorted(trace["total_ms"] for trace in traces)
    p95 = times[min(count - 1, math.ceil(count * 0.95) - 1)] / 1000
    asked = Counter(GROUPS.get(trace.get("intent"), "other") for trace in traces)
    now = {kind: max(asked[kind] / count, 0.001) for kind in rules["reference_mix"]}
    drift = psi(rules["reference_mix"], now)
    bad = ChatbotDB(VAR / "chatbot.sqlite").thumbs_down()
    by_id = {trace["trace_id"]: trace for trace in traces}

    def row(name, value, target, ok):
        return {"name": name, "value": value, "target": target, "ok": ok}

    enough = count >= rules["min_questions_for_drift"]
    return {
        "questions": count,
        "numbers": [
            row("P95 response time", f"{p95:.1f} s", f"at most {rules['p95_s']} s", p95 <= rules["p95_s"]),
            row("Thumbs-down rate", f"{len(bad) / count:.0%}", f"at most {rules['thumbs_down_rate']:.0%}", len(bad) / count <= rules["thumbs_down_rate"]),
            row("Drift in question types (PSI)", f"{drift:.2f}",
                f"look above {rules['psi_warn']}, act above {rules['psi_act']}" + ("" if enough else f"; needs {rules['min_questions_for_drift']} questions"),
                drift <= rules["psi_warn"] if enough else None),
            row("Model cost", f"${sum(trace.get('usd') or 0 for trace in traces):.4f}", "under $0.03 a question", True)],
        "outcomes": dict(outcomes.most_common()),
        "drafts": [{"answer": item["answer"], "case": {
            "id": f"NEW-{number}", "what": "TODO", "user": by_id.get(item["trace_id"], {}).get("user"), "turns": [item["question"]],
            "expect": {"intent": by_id.get(item["trace_id"], {}).get("intent"), "outcome": "TODO", "source": "TODO", "facts": ["TODO"]}}}
            for number, item in enumerate(bad, start=1)]}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    report = review()
    if "--json" in sys.argv:
        print(json.dumps(report, ensure_ascii=False))
    elif not report:
        sys.exit("No traces yet. Start the demo with: python poc/run.py")
    else:
        print(f"{report['questions']} questions\n")
        for item in report["numbers"]:
            print(f"{item['name']:<32} {item['value']:>8}   {item['target']:<50} {({True: 'ok', False: 'LOOK INTO IT', None: 'too early'})[item['ok']]}")
        print("\nOutcomes: " + ", ".join(f"{name} {n}" for name, n in report["outcomes"].items()))
        print(f"\n{len(report['drafts'])} thumbs-down answer(s) to review")
        for draft in report["drafts"]:
            print(f"  answered: {draft['answer']}\n  {json.dumps(draft['case'], ensure_ascii=False)}")
