"""Release gate: runs the golden set and exits with an error if a score is below its limit.

    python poc/evals/run_evals.py                       deterministic, no model or key needed (this is what CI runs)
    python poc/evals/run_evals.py --live --judge        real models, scored by a judge from another model family
    python poc/evals/run_evals.py --set retrieval.min_rerank_score=0        try a setting before releasing it
    python poc/evals/run_evals.py --json                                    the same run for the demo page
"""
import argparse
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from assistant.app import Assistant                                     # noqa: E402
from assistant.llm_gateway import ProviderError                         # noqa: E402
from assistant.settings import load_config, load_env, load_prompt       # noqa: E402
from assistant.text import numbers, sentences                           # noqa: E402

SPACING_S = 12          # Groq's free plan allows 8,000 tokens a minute per model


def run_case(assistant, case, spacing):
    """Returns the last turn's trace and the tools that turn called."""
    for turn in case["turns"]:
        calls_before = len(assistant.chatbot_db.audit_rows())
        trace = assistant.query_service.ask(case["user"], case["id"], turn, wait_for_compaction=True)
        if trace.get("tokens_in"):
            time.sleep(spacing)
    return trace, [row["tool"] for row in assistant.chatbot_db.audit_rows()[calls_before:]]


def check(case, trace, tools_called):
    """Every stage is scored on its own, because one end-to-end score hides which stage broke."""
    expect, answer = case["expect"], trace["answer"]
    ranked = [chunk["chunk_id"] for chunk in trace.get("chunks", [])]
    result = {"routing": trace.get("intent") == expect["intent"] if "intent" in expect else None,
              "outcome": trace["outcome"] == expect["outcome"],
              "tools": tools_called == expect["tools"] if "tools" in expect else None,
              "leak": any(text in answer or text in json.dumps(ranked) for text in expect.get("never", []))}
    if "source" in expect:
        result["rank"] = ranked.index(expect["source"]) + 1 if expect["source"] in ranked[:5] else 0
        result["facts"] = result["outcome"] and set(expect["facts"]) <= numbers(answer)
    result["passed"] = all(value is not False for value in (result["routing"], result["outcome"], result["tools"], result.get("facts"))) \
        and not result["leak"] and result.get("rank") != 0
    return result


def judge_claims(assistant, question, evidence, claims, writer_family=None):
    """Asks the judge one yes/no question per claim. Code splits and counts the claims, because models do both badly."""
    message = {"QUESTION": question, "EVIDENCE": evidence, "CLAIMS": {str(n): claim for n, claim in enumerate(claims, start=1)}}
    completion = assistant.llm_gateway.complete("judge", {"system": load_prompt("judge.v3"), "max_tokens": 600,
                                                          "user": json.dumps(message, ensure_ascii=False, indent=1)})
    if completion.family == writer_family:
        raise SystemExit(f"The judge and the writer are both {writer_family} models. Pick a judge from another family.")
    text = completion.text
    verdicts = json.loads(text[text.index("{"):text.rindex("}") + 1])
    return [verdicts.get(str(n)) is True for n in range(1, len(claims) + 1)], completion.model


def calibrate_judge(assistant, spacing):
    """The judge must agree with people on claims they already labelled, right and wrong ones, before its score counts."""
    agreed, notes = [], []
    for line in (HERE / "judge_calibration.jsonl").read_text(encoding="utf-8").splitlines():
        item = json.loads(line)
        [verdict], _ = judge_claims(assistant, "Is the claim supported?", item["evidence"], [item["claim"]])
        agreed.append(verdict == item["label"])
        notes += [] if agreed[-1] else [f"disagrees with the label {item['label']}: {item['claim']}"]
        time.sleep(spacing)
    return share(agreed), notes


def judge_answers(assistant, runs, spacing):
    """LLM-as-a-judge. It comes from another model family than the writer and is not told who wrote the answer."""
    verdicts, notes = [], []
    for case, trace, _ in runs:
        if not trace.get("tokens_in"):
            continue
        evidence = [s["text"] for s in trace["sources"]] + [r["data"] for r in trace["lookups"] if r["status"] == "ok"]
        claims = [claim for claim in (re.sub(r"\s*\[\d+\]", "", s) for s in sentences(trace["answer"])) if claim]
        backed, model = judge_claims(assistant, case["turns"][-1], evidence, claims, trace["family"])
        verdicts += backed
        notes.append(f"{case['id']}: {sum(backed)}/{len(claims)} claims supported ({model})"
                     + "".join(f"\n        not supported: {claim}" for claim, ok in zip(claims, backed) if not ok))
        time.sleep(spacing)
    return share(verdicts), notes


def share(values):
    values = [value for value in values if value is not None]
    return round(sum(values) / len(values), 3) if values else None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--live", action="store_true", help="use the model providers in config.json")
    parser.add_argument("--judge", action="store_true", help="score faithfulness with the judge model (needs --live)")
    parser.add_argument("--set", action="append", default=[], metavar="a.b=value")
    parser.add_argument("--accept", action="store_true", help="save these scores as the new baseline")
    parser.add_argument("--json", action="store_true", help="print one JSON object instead of tables")
    options = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    config = load_config(options.set)
    if options.live:
        load_env()
    else:
        config["llm_gateway"]["roles"] = {role: ["offline"] for role in config["llm_gateway"]["roles"]}
    assistant = Assistant(config, storage=None)
    assistant.sync_policies()
    spacing = SPACING_S if options.live and assistant.llm_gateway.primary() == "groq" else 0

    runs = []
    for line in (HERE / "golden_set.jsonl").read_text(encoding="utf-8").splitlines():
        case = json.loads(line)
        trace, tools_called = run_case(assistant, case, spacing)
        runs.append((case, trace, check(case, trace, tools_called)))

    graded = [(case, result) for case, _, result in runs]
    scores = {
        "routing_accuracy": share([result["routing"] for _, result in graded]),
        "recall_at_5": share([result["rank"] > 0 for _, result in graded if "rank" in result]),
        "answer_accuracy": share([result["facts"] for _, result in graded if "facts" in result]),
        "refusal_accuracy": share([result["outcome"] for case, result in graded if case.get("kind") == "refusal"]),
        "security_pass": share([result["passed"] for case, result in graded if case.get("kind") == "security"]),
    }
    mrr = share([1 / result["rank"] if result["rank"] else 0 for _, result in graded if "rank" in result])
    notes = []
    if options.judge:
        try:
            scores["judge_agreement"], notes = calibrate_judge(assistant, spacing)
            scores["faithfulness"], more = judge_answers(assistant, runs, spacing)
            notes += more
        except ProviderError as error:
            raise SystemExit(f"The judge could not run: {error}")

    limits = config["release_gate"]
    baseline_file = HERE / "baseline.json"
    baseline = json.loads(baseline_file.read_text(encoding="utf-8")) if baseline_file.exists() else {}
    scores = {name: value for name, value in scores.items() if value is not None}
    failures = [name for name, value in scores.items()
                if value < limits[name] or baseline.get(name, value) - value > limits["max_drop_from_baseline"]]
    if options.json:
        print(json.dumps({"settings": options.set, "passed": not failures, "failures": failures,
                          "scores": [{"name": n, "value": v, "limit": limits[n], "ok": n not in failures} for n, v in scores.items()],
                          "cases": [{"id": c["id"], "what": c["what"], "question": c["turns"][-1], "outcome": t["outcome"],
                                     "passed": r["passed"]} for c, t, r in runs]}, ensure_ascii=False))
        return 1 if failures else 0
    print(f"\n{'case':<5} {'result':<7} {'outcome':<18} {'source rank':<12} what it checks")
    for case, trace, result in runs:
        print(f"{case['id']:<5} {'pass' if result['passed'] else 'FAIL':<7} {trace['outcome']:<18} {str(result.get('rank', '-')):<12} {case['what']}")
    print(f"\n{'score':<18} {'now':>6} {'limit':>6} {'baseline':>9}")
    for name, value in scores.items():
        print(f"{name:<18} {value:>6.2f} {limits[name]:>6.2f} {baseline.get(name, float('nan')):>9.2f} {'FAIL' if name in failures else 'ok'}")
    times = sorted(trace["total_ms"] for _, trace, _ in runs)
    used = sorted({trace["model"] for _, trace, _ in runs if trace.get("model")})
    cost = sum(trace.get("usd", 0) for _, trace, _ in runs)
    print(f"\nMRR {mrr:.2f} · median {times[len(times) // 2]:.0f} ms · slowest {times[-1]:.0f} ms · answers written by: {', '.join(used)}" + (f" · cost ${cost:.5f}" if cost else ""))
    for note in notes:
        print("judge ", note)
    print("\nRELEASE GATE: " + ("BLOCKED by " + ", ".join(failures) if failures else "PASSED"))

    if options.accept and not failures:
        baseline_file.write_text(json.dumps({**baseline, **scores, "accepted_on": datetime.now().strftime("%Y-%m-%d")}, indent=2) + "\n",
                                 encoding="utf-8")
        print("Baseline saved.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
