"""Architecture rules as tests. Each rule comes from an ADR or a principle, and a broken rule fails the build.

    python poc/evals/check_architecture.py
"""
import html
import json
import re
import sys
from pathlib import Path

POC = Path(__file__).resolve().parent.parent
DIAGRAMS = POC.parent / "diagrams"

# The one list of component names. C1, C2, C3 and the hooks diagram may use no other name for these ids.
COMPONENTS = json.loads((DIAGRAMS / "component-names.json").read_text(encoding="utf-8"))


def titles(path):
    """{component id: title} for every box in a .drawio file."""
    found = {}
    for cell_id, value in re.findall(r'<mxCell id="([^"]+)" value="([^"]*)"[^>]*vertex="1"', path.read_text(encoding="utf-8")):
        title = re.search(r"<b[^>]*>(.*?)</b>", html.unescape(value))
        if title:
            found[cell_id] = html.unescape(title[1])
    return found


def names_match_in_every_diagram():
    wrong = []
    for path in sorted(DIAGRAMS.glob("capstone-*.drawio")):
        wrong += [f"{path.name}: '{title}' should be '{COMPONENTS[i]}'" for i, title in titles(path).items()
                  if i in COMPONENTS and title != COMPONENTS[i]]
    return wrong


def only_the_tool_gateway_reaches_business_data():
    return [path.name for path in (POC / "assistant").glob("*.py")
            if "business_api" in path.read_text(encoding="utf-8") and path.name != "tool_gateway.py"]


def only_the_llm_gateway_calls_models():
    return [path.name for path in (POC / "assistant").glob("*.py")
            if re.search(r"urllib|requests|openai|groq", path.read_text(encoding="utf-8")) and path.name != "llm_gateway.py"]


def every_write_tool_needs_a_person():
    tools = json.loads((POC / "contracts" / "tools.json").read_text(encoding="utf-8"))["tools"]
    return [tool["name"] for tool in tools if not tool["annotations"]["readOnlyHint"]
            and (tool["_meta"]["policy"]["approval"] != "human" or tool["_meta"]["policy"]["execution_enabled"])]


def the_judge_is_from_another_family():
    providers = json.loads((POC / "config.json").read_text(encoding="utf-8"))["llm_gateway"]["providers"]
    return [name for name, provider in providers.items()
            if provider["models"]["judge"]["family"] == provider["models"]["generate"]["family"]]


RULES = {
    "Component names match in every diagram": names_match_in_every_diagram,
    "Only the Tool Gateway reaches business data (ADR-003)": only_the_tool_gateway_reaches_business_data,
    "Only the LLM Gateway calls models (ADR-006)": only_the_llm_gateway_calls_models,
    "Every write tool waits for a person (ADR-008)": every_write_tool_needs_a_person,
    "The judge comes from another model family": the_judge_is_from_another_family,
}

if __name__ == "__main__":
    failed = 0
    for rule, check in RULES.items():
        problems = check()
        failed += bool(problems)
        print(f"{'FAIL' if problems else 'ok':<5}{rule}" + "".join(f"\n       {problem}" for problem in problems))
    sys.exit(1 if failed else 0)
