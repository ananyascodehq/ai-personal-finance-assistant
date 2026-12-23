r"""Does the model pick the right tool for each question in question_set.py?

Calls a real model, so it is skipped unless asked for (PowerShell):
    $env:RUN_LLM_TESTS=1; .\venv\Scripts\python.exe -m pytest tests/test_tool_choice.py
Uses the model in LLM_PROVIDER, with no fallback.
"""

import os

import pytest

if not os.getenv("RUN_LLM_TESTS"):
    pytest.skip("calls a real model, set RUN_LLM_TESTS=1", allow_module_level=True)

from backend.chatbot.graph import build_graph
from backend.chatbot.tools import set_expense_file
from tests.question_set import QUESTIONS
from tests.run_questions import tool_problems


@pytest.fixture(scope="module")
def app():
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("LLM_FALLBACK", "none")
        yield build_graph()


@pytest.mark.parametrize("q", QUESTIONS, ids=lambda q: f"{q['id']}-{q['tool']}")
def test_tool_choice(app, q):
    set_expense_file(q["file"])
    messages = app.invoke({"messages": [("user", q["ask"])]})["messages"]
    calls = [c for m in messages if m.type == "ai" for c in m.tool_calls]
    assert tool_problems(q, calls) == []
