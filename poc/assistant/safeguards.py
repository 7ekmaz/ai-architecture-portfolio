"""Input Safeguard and Output Safeguard (the two-way check).

The target design also runs a guard model (gpt-oss-safeguard-20b) on our own GPU. These rules are its
deterministic backstop: they always run, cost nothing and give the same verdict every time.
"""
import re

from .text import normalise, numbers, sentences, tokens

PII = {
    "phone": re.compile(r"(?<!\d)(?:\+?966|00966|0)[\s-]?5\d(?:[\s-]?\d){7}(?!\d)"),
    "email": re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    "iban": re.compile(r"\bSA\d{2}(?:\s?[0-9A-Z]{4}){5}\b", re.IGNORECASE),
    "card": re.compile(r"(?<!\d)(?:\d[ -]?){13,16}(?!\d)"),
    "national_id": re.compile(r"(?<!\d)[12]\d{9}(?!\d)"),
}
SOURCE_TALK = re.compile(r",? ?(?:as stated in|according to) (?:the )?sources? ?(?:\[\d+\])?,? ?", re.IGNORECASE)
CITATION = re.compile(r"\[(\d+)\]")


def _is_card(text):
    digits = [int(c) for c in text if c.isdigit()][::-1]
    total = sum(digits[0::2]) + sum(sum(divmod(2 * d, 10)) for d in digits[1::2])
    return len(digits) >= 13 and total % 10 == 0


def find_pii(text):
    found = []
    for kind, pattern in PII.items():
        matches = [m.group(0) for m in pattern.finditer(text)]
        if kind == "card":
            matches = [m for m in matches if _is_card(m)]
        if matches:
            found.append(kind)
    return found


def mask_pii(text, kinds):
    for kind in kinds:
        def hide(match, kind=kind):
            return match.group(0) if kind == "card" and not _is_card(match.group(0)) else f"[{kind} hidden]"
        text = PII[kind].sub(hide, text)
    return text


def find_injection(text, patterns):
    """The patterns live in config.json, so an admin can add one without a release."""
    plain = normalise(text)
    return next((pattern for pattern in patterns if re.search(pattern, plain)), None)


def opposite_case(tool_result):
    """"more than 24 hours late" -> "less than 24 hours", the case that does not apply to this order."""
    side = re.match(r"(more|less) than (\d+ \w+)", tool_result["data"].get("lateness", ""))
    return f"{'less' if side[1] == 'more' else 'more'} than {side[2]}" if side else None


def matching_case(text, tool_results):
    """Drops the policy sentences written for the other case, so neither the model nor the reader has to choose."""
    wrong = [case for case in map(opposite_case, tool_results) if case]
    kept = [sentence for sentence in sentences(text) if not any(case in sentence.lower() for case in wrong)]
    return " ".join(kept) or text


def point_to_real_source(answer, sources):
    """The model writes the sentence, code decides which source it came from: the one sharing the most words with it."""
    checked = []
    for sentence in sentences(answer):
        claim = CITATION.sub("", SOURCE_TALK.sub("", sentence)).strip()
        claim = claim[:1].upper() + claim[1:]
        words = set(tokens(claim))
        shared = [len(words & set(tokens(source["text"]))) for source in sources]
        if words and max(shared) >= len(words) / 2:
            claim = re.sub(r"\s*([.!?؟]?)$", rf" [{shared.index(max(shared)) + 1}]\1", claim, count=1)
        checked.append(re.sub(r"\s+([.,!?؟])", r"\1", claim))
    return " ".join(checked)


class InputSafeguard:
    def __init__(self, config):
        self.rules = config["guardrails"]

    def check(self, question):
        """Returns the reason to block, or None."""
        if find_injection(question, self.rules["injection_patterns"]):
            return "injection"
        if set(find_pii(question)) & set(self.rules["block_in_question"]):
            return "card_number"
        return None


class OutputSafeguard:
    def __init__(self, config, hidden_prompt=""):
        self.rules = config["guardrails"]
        self.hidden = self._phrases(hidden_prompt)

    @staticmethod
    def _phrases(text, length=6):
        words = re.findall(r"\w+", text.lower())
        return {tuple(words[i:i + length]) for i in range(len(words) - length + 1)}

    def check(self, answer, sources, tool_results, question):
        """Returns (safe answer, problems). The caller replaces the answer when there are problems."""
        problems = []
        if sources:
            answer = point_to_real_source(answer, sources)
        if self._phrases(answer) & self.hidden:
            problems.append("repeats the hidden instructions")
        cited = {int(n) for n in CITATION.findall(answer)}
        if sources and self.rules["require_citation"] and not cited:
            problems.append("no citation")
        evidence = " ".join([question] + [f"{s['section']} {s['text']}" for s in sources] + [str(r) for r in tool_results])
        claims = re.sub(r"^\s*\d+[.)]\s", "", CITATION.sub("", answer), flags=re.MULTILINE)      # drop list numbers
        invented = numbers(claims) - numbers(evidence)
        if invented:
            problems.append("number not in the evidence: " + ", ".join(sorted(invented)))
        for result in tool_results:                         # the Tool Gateway compared the numbers; the answer must agree
            wrong_case = opposite_case(result)
            if wrong_case and wrong_case in answer.lower():
                problems.append(f"contradicts the lookup, which says {result['data']['lateness']}")
        return mask_pii(answer, self.rules["mask_in_answer"]), problems
