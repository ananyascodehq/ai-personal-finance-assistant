"""Run the question set on each model and print a pass/fail table.

Run from the project folder (not collected by pytest, it calls real models):
    .\\venv\\Scripts\\python.exe -m tests.run_questions            # groq and ollama
    .\\venv\\Scripts\\python.exe -m tests.run_questions groq       # one model

Each model runs alone (LLM_FALLBACK=none), so you know who answered.
A question passes when:
    1. the expected tool was called (checked in the message history),
    2. the reply has the true answer,
    3. the reply has no number that is not in a tool result or the question
       (whole numbers up to 10 are ignored, they are list numbering).
"""

import os
import re
import sys

from backend.analysis.processor import InvalidExpenseFile
from backend.chatbot.graph import build_graph
from backend.chatbot.llm import LLMConfigError
from backend.chatbot.tools import set_expense_file
from tests.question_set import EMPTY_FILE, QUESTIONS, TOOL_DEFAULTS

NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def numbers(text):
    return {float(n.replace(",", "")) for n in NUMBER.findall(text)}


def tool_problems(q, calls):
    """Was the right tool called with the right arguments?"""
    if q["tool"] is None:
        return [f"called {calls[0]['name']}, no tool should be used"] if calls else []
    named = [c for c in calls if c["name"] == q["tool"]]
    if not named:
        called = ", ".join(c["name"] for c in calls) or "no tool"
        return [f"expected {q['tool']}, got {called}"]
    problems = []
    for key, want in q.get("args", {}).items():
        got = [str(c["args"].get(key, TOOL_DEFAULTS.get(key))).lower() for c in named]
        if str(want).lower() not in got:
            problems.append(f"{key}: expected {want}, got {', '.join(got)}")
    return problems


def check(q, messages):
    """Return a list of problems (empty = pass)."""
    problems = []
    calls = [c for m in messages if m.type == "ai" for c in m.tool_calls]
    reply = str(messages[-1].content)
    # Curly quotes become straight ones so "isn't" matches "isn’t".
    text = reply.lower().replace(",", "").translate(str.maketrans("“”‘’", "\"\"''"))

    problems += tool_problems(q, calls)
    if q["tool"] is None and "₹" in reply:
        problems.append("reply has an amount")

    for item in q["expect"]:
        options = item if isinstance(item, tuple) else (item,)
        if not any(o.lower() in text for o in options):
            problems.append(f"reply missing {options[0]!r}")

    allowed = numbers(q["ask"])
    for m in messages:
        if m.type == "tool":
            allowed |= numbers(str(m.content))
    stray = sorted(n for n in numbers(reply) if n not in allowed and not (n <= 10 and n == int(n)))
    if stray:
        problems.append(f"numbers not from a tool: {', '.join(f'{n:g}' for n in stray)}")
    return problems


def run_model(provider):
    """Return {question id: list of problems}, or None if the model can't start."""
    os.environ["LLM_PROVIDER"] = provider
    os.environ["LLM_FALLBACK"] = "none"
    results = {}
    for path in dict.fromkeys(q["file"] for q in QUESTIONS):
        set_expense_file(path)
        try:
            app = build_graph()
        except LLMConfigError as error:
            print(f"{provider}: can't start: {error}")
            return None
        for q in (q for q in QUESTIONS if q["file"] == path):
            try:
                messages = app.invoke({"messages": [("user", q["ask"])]})["messages"]
                results[q["id"]] = check(q, messages)
            except Exception as error:
                results[q["id"]] = [f"error: {error}"]
    return results


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    providers = sys.argv[1:] or ["groq", "ollama"]

    try:
        set_expense_file(EMPTY_FILE)
        start = "FAIL (file was accepted)"
    except InvalidExpenseFile as error:
        start = f"PASS ({error})"
    print(f"Empty file check: {start}\n")

    all_results = {p: run_model(p) for p in providers}

    print(f"{'#':<3} {'question':<45}" + "".join(f"{p:<8}" for p in providers))
    for q in QUESTIONS:
        row = f"{q['id']:<3} {q['ask'][:44]:<45}"
        for p in providers:
            r = all_results[p]
            row += f"{'-' if r is None else 'FAIL' if r[q['id']] else 'PASS':<8}"
        print(row)

    for p in providers:
        r = all_results[p]
        if r is None:
            continue
        print(f"\n{p}: {sum(not v for v in r.values())}/{len(r)} passed")
        for q in QUESTIONS:
            for problem in r[q["id"]]:
                print(f"  #{q['id']} {problem}")


if __name__ == "__main__":
    main()
